from langchain_core.tools import BaseTool

from app.agent.tools.audio import AUDIO_TOOLS
from app.agent.tools.images import IMAGE_TOOLS
from app.agent.tools.memory import MEMORY_TOOLS
from app.agent.tools.productivity import PRODUCTIVITY_TOOLS
from app.agent.tools.schedules import SCHEDULE_TOOLS
from app.agent.tools.web import WEB_TOOLS


def get_default_tools() -> list[BaseTool]:
    """Return all built-in tools available to the LangGraph agent."""
    return [
        *PRODUCTIVITY_TOOLS,
        *WEB_TOOLS,
        *MEMORY_TOOLS,
        *SCHEDULE_TOOLS,
        *IMAGE_TOOLS,
        *AUDIO_TOOLS,
    ]


__all__ = [
    "AUDIO_TOOLS",
    "IMAGE_TOOLS",
    "MEMORY_TOOLS",
    "PRODUCTIVITY_TOOLS",
    "SCHEDULE_TOOLS",
    "WEB_TOOLS",
    "get_default_tools",
]
