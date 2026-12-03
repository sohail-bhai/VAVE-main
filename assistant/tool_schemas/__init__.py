"""The JSON schemas VAVE offers the model - data, not logic.

Split out of tool_registry (roadmap R4.4), and split again by domain, because
one list of every schema is a wall of JSON that nobody can navigate. Each
domain module holds its own tools as pure data; this module only joins them
into LLM_TOOLS, the one list the model is given. tool_registry re-exports
LLM_TOOLS and WEB_TOOLS, so ai_brain, agent_loop and every other caller are
unchanged. Nothing here imports the registry: a schema is pure data.
"""

from assistant.tool_schemas.web import WEB_TOOLS
from assistant.tool_schemas.google import GOOGLE_TOOLS
from assistant.tool_schemas.desktop import DESKTOP_TOOLS
from assistant.tool_schemas.system import SYSTEM_TOOLS
from assistant.tool_schemas.files import FILE_TOOLS
from assistant.tool_schemas.agents import AGENT_TOOLS
from assistant.tool_schemas.coding import CODING_TOOLS
from assistant.tool_schemas.notifications import NOTIFICATION_TOOLS
from assistant.tool_schemas.knowledge import KNOWLEDGE_TOOLS
from assistant.tool_schemas.self_evolution import SELF_EVOLUTION_TOOLS

LLM_TOOLS = (
    WEB_TOOLS +
    GOOGLE_TOOLS +
    DESKTOP_TOOLS +
    SYSTEM_TOOLS +
    FILE_TOOLS +
    AGENT_TOOLS +
    CODING_TOOLS +
    NOTIFICATION_TOOLS +
    KNOWLEDGE_TOOLS +
    SELF_EVOLUTION_TOOLS
)

__all__ = [
    "LLM_TOOLS",
    "WEB_TOOLS",
    "GOOGLE_TOOLS",
    "DESKTOP_TOOLS",
    "SYSTEM_TOOLS",
    "FILE_TOOLS",
    "AGENT_TOOLS",
    "CODING_TOOLS",
    "NOTIFICATION_TOOLS",
    "KNOWLEDGE_TOOLS",
    "SELF_EVOLUTION_TOOLS",
]
