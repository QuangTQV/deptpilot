"""Deterministic offline provider (spec 4.7): scripted responses, then fixture rules."""

import hashlib
import json
from collections import deque
from collections.abc import Callable

from app.llm.types import Block, Capabilities, ChatRequest, ChatResponse, HealthStatus, Usage

# A rule sees the request and may return a response; the first match wins.
Rule = Callable[[str, ChatRequest], ChatResponse | None]


def _last_user_text(req: ChatRequest) -> str:
    for message in reversed(req.messages):
        if message.role == "user":
            for block in message.content:
                if block.type == "text" and block.text:
                    return block.text
    return ""


def _approx_tokens(req: ChatRequest) -> int:
    chars = sum(len(b.text or "") for m in req.messages for b in m.content)
    return max(1, chars // 4)


class FakeProvider:
    model = "fake"

    def __init__(self, responses: list[ChatResponse] | None = None) -> None:
        self.responses: deque[ChatResponse] = deque(responses or [])
        self.requests: list[tuple[str, ChatRequest]] = []
        self.rules: list[Rule] = []

    def script(self, *responses: ChatResponse) -> None:
        self.responses.extend(responses)

    async def chat(self, req: ChatRequest, task: str = "chat_default") -> ChatResponse:
        self.requests.append((task, req))
        if self.responses:
            response = self.responses.popleft()
        else:
            response = self._from_rules(task, req)
        response.usage = Usage(
            _approx_tokens(req), sum(len(b.text or "") for b in response.content) // 4
        )
        response.model = self.model
        return response

    def _from_rules(self, task: str, req: ChatRequest) -> ChatResponse:
        for rule in self.rules:
            found = rule(task, req)
            if found is not None:
                return found
        if req.response_schema is not None:
            return ChatResponse([Block(type="text", text=json.dumps({}))], "end_turn")
        digest = hashlib.sha256(_last_user_text(req).encode()).hexdigest()[:8]
        return ChatResponse(
            [Block(type="text", text=f"(FakeProvider {digest}) Tôi đã nhận câu hỏi.")], "end_turn"
        )

    async def health(self) -> HealthStatus:
        return HealthStatus(True, "fake")

    def capabilities(self) -> Capabilities:
        return Capabilities(tool_calling=True, parallel_tools=True, json_schema=True)


def tool_call(name: str, args: dict[str, object], call_id: str = "call_1") -> ChatResponse:
    """Helper for scripting: a response asking for one tool call."""
    return ChatResponse(
        [Block(type="tool_use", tool_use_id=call_id, name=name, input=dict(args))], "tool_use"
    )


def text_reply(text: str) -> ChatResponse:
    return ChatResponse([Block(type="text", text=text)], "end_turn")
