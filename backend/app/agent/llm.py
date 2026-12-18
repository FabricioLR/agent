import asyncio
from collections.abc import AsyncIterator, Iterator, Sequence
from typing import Any

from langchain_core.callbacks import (
    AsyncCallbackManagerForLLMRun,
    CallbackManagerForLLMRun,
)
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool

from app.config import Settings


class LLMConfigurationError(RuntimeError):
    """Raised when the configured LLM provider is invalid or missing credentials."""


def extract_text_content(content: Any) -> str:
    """Normalize string or content-block list payloads into plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return ""


class MockChatModel(BaseChatModel):
    """Deterministic streaming chat model used for offline development and pytest."""

    model_name: str = "mock-chat"

    @property
    def _llm_type(self) -> str:
        return "mock"

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Any | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, AIMessage]:
        return self

    def _build_reply(self, messages: list[BaseMessage]) -> str:
        human_messages = [
            extract_text_content(m.content).strip()
            for m in messages
            if isinstance(m, HumanMessage)
        ]
        latest = human_messages[-1] if human_messages else ""
        if len(human_messages) <= 1:
            return f"[mock] You said: {latest}"
        previous = human_messages[-2]
        return (
            f"[mock] Turn {len(human_messages)} received: {latest} "
            f"(remembered previous message: {previous})"
        )

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        reply = self._build_reply(messages)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=reply))])

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        reply = self._build_reply(messages)
        tokens = reply.split(" ")
        for idx, token in enumerate(tokens):
            piece = token if idx == 0 else f" {token}"
            chunk = ChatGenerationChunk(message=AIMessageChunk(content=piece))
            if run_manager:
                run_manager.on_llm_new_token(piece, chunk=chunk)
            yield chunk

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        reply = self._build_reply(messages)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=reply))])

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        reply = self._build_reply(messages)
        tokens = reply.split(" ")
        for idx, token in enumerate(tokens):
            piece = token if idx == 0 else f" {token}"
            chunk = ChatGenerationChunk(message=AIMessageChunk(content=piece))
            if run_manager:
                await run_manager.on_llm_new_token(piece, chunk=chunk)
            yield chunk
            await asyncio.sleep(0.01)


def build_chat_model(settings: Settings) -> BaseChatModel:
    provider = settings.llm_provider.strip().lower()

    if provider == "mock":
        return MockChatModel()

    if provider == "openai":
        if not settings.openai_api_key:
            raise LLMConfigurationError(
                "OPENAI_API_KEY is not set. Add it to .env or switch LLM_PROVIDER."
            )
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=settings.llm_model,
            temperature=settings.llm_temperature,
            api_key=settings.openai_api_key,
            streaming=True,
        )

    if provider == "anthropic":
        if not settings.anthropic_api_key:
            raise LLMConfigurationError(
                "ANTHROPIC_API_KEY is not set. Add it to .env or switch LLM_PROVIDER."
            )
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=settings.llm_model,
            temperature=settings.llm_temperature,
            api_key=settings.anthropic_api_key,
        )

    if provider in ("google_genai", "gemini", "google"):
        if not settings.google_api_key:
            raise LLMConfigurationError(
                "GOOGLE_API_KEY is not set. Add it to .env or switch LLM_PROVIDER."
            )
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=settings.llm_model,
            temperature=settings.llm_temperature,
            google_api_key=settings.google_api_key,
            vertexai=True
        )

    if provider == "groq":
        if not settings.groq_api_key:
            raise LLMConfigurationError(
                "GROQ_API_KEY is not set. Add it to .env or switch LLM_PROVIDER."
            )
        from langchain_groq import ChatGroq

        return ChatGroq(
            model=settings.llm_model,
            temperature=settings.llm_temperature,
            groq_api_key=settings.groq_api_key,
            streaming=True,
        )

    if provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(
            model=settings.llm_model,
            temperature=settings.llm_temperature,
            base_url=settings.ollama_base_url,
        )

    raise LLMConfigurationError(
        f"Unsupported LLM_PROVIDER '{settings.llm_provider}'. "
        "Supported values: openai, anthropic, google_genai, groq, ollama, mock."
    )
