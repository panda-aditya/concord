"""Providers for tests and demos: scripted replies, and one that is always down."""

from collections.abc import Callable
from dataclasses import dataclass, field

from concord.llm.client import LLMRequest, LLMUnavailableError


@dataclass
class ScriptedProvider:
    """Answers each request with `answer(request)`. Records every request it was sent."""

    answer: Callable[[LLMRequest], str]
    model: str = "scripted"
    name: str = "scripted"
    requests: list[LLMRequest] = field(default_factory=list[LLMRequest])

    @property
    def settings(self) -> dict[str, object]:
        return {}

    def complete(self, request: LLMRequest) -> str:
        self.requests.append(request)
        return self.answer(request)


@dataclass
class DownProvider:
    """A provider whose server is unreachable: every request fails."""

    model: str = "down"
    name: str = "down"
    calls: int = 0

    @property
    def settings(self) -> dict[str, object]:
        return {}

    def complete(self, request: LLMRequest) -> str:
        self.calls += 1
        raise LLMUnavailableError("connection refused (simulated outage)")
