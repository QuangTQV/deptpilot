"""Tool contract (spec 4.4)."""

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal

from pydantic import BaseModel

from app.rbac.policy import Principal, Resource

Risk = Literal["read", "write", "external"]


class ToolInputError(Exception):
    """A deterministic check refused the arguments; the message is shown to the model."""


@dataclass(frozen=True)
class ToolContext:
    user: Principal
    job_id: uuid.UUID | None = None
    # Set when a confirmed approval runs: who confirmed it (may differ from ``user``).
    confirmed_by: Principal | None = None


@dataclass
class ToolResult:
    status: Literal["ok", "error", "denied", "pending_confirmation"]
    data: dict[str, Any] = field(default_factory=dict)
    approval_id: uuid.UUID | None = None


class Tool(ABC):
    name: ClassVar[str]
    description: ClassVar[str]
    InputModel: ClassVar[type[BaseModel]]
    risk: ClassVar[Risk]
    permission: ClassVar[str]
    # "requester", or "permission:<name>" for a second person (e.g. a manager) to confirm.
    confirm_by: ClassVar[str] = "requester"
    requires_confirmation_override: ClassVar[bool | None] = None

    @property
    def requires_confirmation(self) -> bool:
        if self.requires_confirmation_override is not None:
            return self.requires_confirmation_override
        return self.risk != "read"

    def input_schema(self) -> dict[str, Any]:
        return self.InputModel.model_json_schema()

    async def resource(self, ctx: ToolContext, args: BaseModel) -> Resource | None:
        """The record the call touches, for department/owner scoping. None = no record."""
        return None

    async def prepare(self, ctx: ToolContext, args: BaseModel) -> str:
        """Validate a side-effect call before asking for confirmation; return the exact,
        human-readable description of what will happen. Raise ToolInputError to refuse."""
        return f"{self.name}: {args.model_dump_json()}"

    @abstractmethod
    async def run(self, ctx: ToolContext, args: BaseModel) -> dict[str, Any]: ...
