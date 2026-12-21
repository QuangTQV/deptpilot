"""Tool registry: modules register tools; the LLM only sees what the requester may use."""

from app.llm.types import ToolSpec
from app.rbac.policy import Principal, permissions_for
from app.tools.base import Tool


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> Tool:
        if tool.name in self._tools:
            raise ValueError(f"tool {tool.name!r} registered twice")
        self._tools[tool.name] = tool
        return tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def tools_for(self, user: Principal) -> list[Tool]:
        if not user.is_active:
            return []
        allowed = permissions_for(user.department, user.role)
        return [t for _, t in sorted(self._tools.items()) if t.permission in allowed]

    def specs_for(self, user: Principal) -> list[ToolSpec]:
        return [ToolSpec(t.name, t.description, t.input_schema()) for t in self.tools_for(user)]


registry = ToolRegistry()
