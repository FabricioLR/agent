import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import BaseTool
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from psycopg_pool import AsyncConnectionPool

from app.agent.llm import build_chat_model, extract_text_content
from app.config import Settings
from app.db.session import AsyncSessionLocal
from app.services.memory import build_memory_context

logger = logging.getLogger(__name__)


def to_psycopg_dsn(database_url: str) -> str:
    """Convert SQLAlchemy psycopg URL to a standard libpq/psycopg DSN."""
    if database_url.startswith("postgresql+psycopg://"):
        return "postgresql://" + database_url.removeprefix("postgresql+psycopg://")
    return database_url


def build_system_prompt(settings: Settings, memory_context: str = "") -> str:
    try:
        tz = ZoneInfo(settings.app_timezone)
    except ZoneInfoNotFoundError:
        tz = UTC
    now_str = datetime.now(tz).strftime("%Y-%m-%d %H:%M %Z")
    prompt = (
        f"You are {settings.agent_name}.\n"
        f"{settings.agent_system_prompt}\n\n"
        f"Current local date and time: {now_str}."
    )
    if memory_context:
        prompt = f"{prompt}\n\n{memory_context}"
    return prompt


class AgentRuntime:
    """Manages LangGraph Postgres checkpointer lifecycle and agent execution."""

    def __init__(self, database_url: str, tools: list[BaseTool] | None = None) -> None:
        self._dsn = to_psycopg_dsn(database_url)
        self._pool: AsyncConnectionPool | None = None
        self._checkpointer: AsyncPostgresSaver | None = None
        self._tools: list[BaseTool] = list(tools or [])

    async def start(self) -> None:
        self._pool = AsyncConnectionPool(
            conninfo=self._dsn,
            max_size=10,
            kwargs={"autocommit": True, "prepare_threshold": 0},
            open=False,
        )
        await self._pool.open()
        self._checkpointer = AsyncPostgresSaver(self._pool)
        await self._checkpointer.setup()
        logger.info("LangGraph AsyncPostgresSaver initialized")

    async def stop(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
            self._checkpointer = None

    @property
    def checkpointer(self) -> AsyncPostgresSaver:
        if self._checkpointer is None:
            raise RuntimeError("AgentRuntime has not been started")
        return self._checkpointer

    def compile_graph(
        self,
        settings: Settings,
        tools: list[BaseTool] | None = None,
        memory_context: str = "",
    ):
        active_tools = list(self._tools if tools is None else tools)
        model = build_chat_model(settings)
        bound_model = model.bind_tools(active_tools) if active_tools else model
        system_prompt = build_system_prompt(settings, memory_context=memory_context)

        async def call_model(state: MessagesState) -> dict[str, Any]:
            prompt_messages = [SystemMessage(content=system_prompt), *state["messages"]]
            response = await bound_model.ainvoke(prompt_messages)
            return {"messages": [response]}

        builder = StateGraph(MessagesState)
        builder.add_node("agent", call_model)
        builder.add_edge(START, "agent")

        if active_tools:
            builder.add_node("tools", ToolNode(active_tools))
            builder.add_conditional_edges("agent", tools_condition)
            builder.add_edge("tools", "agent")
        else:
            builder.add_edge("agent", END)

        return builder.compile(checkpointer=self.checkpointer)

    async def stream_turn(
        self,
        conversation_id: str,
        user_content: str,
        settings: Settings,
        tools: list[BaseTool] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        memory_context = ""
        try:
            async with AsyncSessionLocal() as session:
                memory_context = await build_memory_context(
                    session, query=user_content, settings=settings
                )
        except Exception as exc:
            logger.warning("Failed to build memory context: %s", exc)

        graph = self.compile_graph(settings, tools=tools, memory_context=memory_context)
        config = {"configurable": {"thread_id": conversation_id}}

        accumulated_text: list[str] = []
        tool_traces: list[dict[str, Any]] = []
        traces_by_id: dict[str, dict[str, Any]] = {}

        async for mode, chunk in graph.astream(
            {"messages": [HumanMessage(content=user_content)]},
            config=config,
            stream_mode=["messages", "updates"],
        ):
            if mode == "messages":
                message_chunk, metadata = chunk
                node = metadata.get("langgraph_node") if isinstance(metadata, dict) else None
                if node == "agent" and isinstance(message_chunk, AIMessageChunk):
                    text = extract_text_content(message_chunk.content)
                    if text:
                        accumulated_text.append(text)
                        yield {"event": "token", "data": {"content": text}}

            elif mode == "updates" and isinstance(chunk, dict):
                if "agent" in chunk:
                    agent_messages = chunk["agent"].get("messages", [])
                    for msg in agent_messages:
                        if isinstance(msg, AIMessage) and msg.tool_calls:
                            for call in msg.tool_calls:
                                call_id = str(call.get("id") or f"call-{len(tool_traces) + 1}")
                                trace = {
                                    "id": call_id,
                                    "name": call.get("name", "unknown"),
                                    "args": call.get("args", {}),
                                    "output": None,
                                    "status": "running",
                                }
                                tool_traces.append(trace)
                                traces_by_id[call_id] = trace
                                yield {
                                    "event": "tool_start",
                                    "data": {
                                        "id": call_id,
                                        "name": trace["name"],
                                        "args": trace["args"],
                                    },
                                }
                        elif isinstance(msg, AIMessage) and not accumulated_text:
                            # Fallback if a provider did not stream token chunks
                            text = extract_text_content(msg.content)
                            if text:
                                accumulated_text.append(text)
                                yield {"event": "token", "data": {"content": text}}

                if "tools" in chunk:
                    tool_messages = chunk["tools"].get("messages", [])
                    for msg in tool_messages:
                        if isinstance(msg, ToolMessage):
                            call_id = str(msg.tool_call_id)
                            output_text = extract_text_content(msg.content)
                            trace = traces_by_id.get(call_id)
                            if trace is not None:
                                trace["output"] = output_text
                                trace["status"] = "completed"
                            else:
                                trace = {
                                    "id": call_id,
                                    "name": msg.name or "tool",
                                    "args": {},
                                    "output": output_text,
                                    "status": "completed",
                                }
                                tool_traces.append(trace)
                                traces_by_id[call_id] = trace
                            yield {
                                "event": "tool_end",
                                "data": {
                                    "id": call_id,
                                    "name": trace["name"],
                                    "output": output_text,
                                },
                            }

        yield {
            "event": "_final",
            "data": {
                "content": "".join(accumulated_text),
                "tool_calls": tool_traces or None,
            },
        }

    async def delete_thread(self, conversation_id: str) -> None:
        if self._checkpointer is None:
            return
        try:
            await self._checkpointer.adelete_thread(conversation_id)
        except Exception as exc:
            logger.warning("Failed to delete LangGraph thread %s: %s", conversation_id, exc)
