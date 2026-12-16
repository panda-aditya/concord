"""Provider interface, response cache and structured (Pydantic-validated) replies.

Every request is keyed by a hash of everything that could change the answer: the provider, the
model, the provider's inference settings (such as the context length), the messages, the reply
schema and the sampling options. Replies are cached on disk
under that key, so an eval rerun makes no new calls and gets byte-identical answers, and a
replay can refuse to call the model at all (`replay_only`).
"""

import hashlib
import json
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ValidationError

Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True)
class Message:
    role: Role
    content: str


@dataclass(frozen=True)
class LLMRequest:
    messages: tuple[Message, ...]
    schema: dict[str, object]
    """JSON schema the reply must follow (passed to providers that can constrain output)."""
    max_tokens: int = 512
    temperature: int = 0
    """Integer so the request hashes the same everywhere; 0 is greedy decoding."""
    seed: int = 0

    def key(self, provider: str, model: str, settings: dict[str, object] | None = None) -> str:
        body = {
            "provider": provider,
            "model": model,
            "settings": settings or {},
            "messages": [[m.role, m.content] for m in self.messages],
            "schema": self.schema,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "seed": self.seed,
        }
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class LLMError(Exception):
    """The model could not produce a usable answer."""


class LLMUnavailableError(LLMError):
    """The provider could not be reached, timed out, or doesn't have the model."""


class BudgetExhaustedError(LLMError):
    """The caller's request budget ran out before this request was sent."""


class RequestBudget(Protocol):
    def spend(self) -> bool:
        """Take one request from the budget; False if none is left."""
        ...


class Provider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    # Optionally, a `settings` property: inference settings that can change a reply (part of
    # the cache key). Providers without one are keyed with no settings.

    def complete(self, request: LLMRequest) -> str:
        """The model's raw reply text. Raises `LLMUnavailableError` if it can't answer."""
        ...


class ResponseCache:
    """Replies on disk, one JSON file per request key."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def _path(self, key: str) -> Path:
        return self.directory / key[:2] / f"{key}.json"

    def get(self, key: str) -> str | None:
        path = self._path(key)
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        reply = data.get("reply")
        return reply if isinstance(reply, str) else None

    def put(self, key: str, provider: str, model: str, reply: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        body = {"key": key, "provider": provider, "model": model, "reply": reply}
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)


@dataclass
class CallStats:
    fresh: int = 0
    cached: int = 0
    invalid: int = 0
    """Replies that failed schema validation (each costs a retry or a fallback)."""
    unavailable: int = 0


@dataclass(frozen=True)
class Exchange:
    """One request and what came back: the reply text, or why there was none. The audit log
    records these, and replay answers from them."""

    key: str
    reply: str | None
    error: str | None = None


@dataclass
class LLMClient:
    """A provider behind the cache. `replay_only` answers from the cache alone and treats a
    miss as the model being unavailable. Every request is appended to `transcript`, cached or
    not, in order."""

    provider: Provider
    cache: ResponseCache | None = None
    replay_only: bool = False
    stats: CallStats = field(default_factory=CallStats)
    transcript: list[Exchange] = field(default_factory=list[Exchange])

    @property
    def model(self) -> str:
        return f"{self.provider.name}:{self.provider.model}"

    def complete(self, request: LLMRequest) -> str:
        settings: dict[str, object] = getattr(self.provider, "settings", {})
        key = request.key(self.provider.name, self.provider.model, settings)
        if self.cache is not None:
            hit = self.cache.get(key)
            if hit is not None:
                self.stats.cached += 1
                self.transcript.append(Exchange(key, hit))
                return hit
        if self.replay_only:
            self.stats.unavailable += 1
            error = f"replay only, and no cached reply for request {key[:12]}"
            self.transcript.append(Exchange(key, None, error))
            raise LLMUnavailableError(error)
        try:
            reply = self.provider.complete(request)
        except LLMUnavailableError as exc:
            self.stats.unavailable += 1
            self.transcript.append(Exchange(key, None, str(exc)[:500]))
            raise
        self.stats.fresh += 1
        self.transcript.append(Exchange(key, reply))
        if self.cache is not None:
            self.cache.put(key, self.provider.name, self.provider.model, reply)
        return reply


def schema_of(model: type[BaseModel]) -> dict[str, object]:
    return model.model_json_schema()


def parse_reply[T: BaseModel](reply: str, model: type[T]) -> T:
    """Validate a reply. Tolerates a fenced code block around the JSON, nothing else."""
    text = reply.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.removeprefix("json").strip()
    return model.model_validate_json(text)


@dataclass(frozen=True)
class Structured[T: BaseModel]:
    value: T | None
    attempts: int
    errors: tuple[str, ...]


def ask_structured[T: BaseModel](
    client: LLMClient,
    messages: Sequence[Message],
    model: type[T],
    max_tokens: int = 512,
    budget: RequestBudget | None = None,
) -> Structured[T]:
    """Ask for a reply matching `model`. An invalid reply gets one retry that quotes the
    validation error; a second invalid reply gives `value=None`. `LLMUnavailableError` propagates,
    so the caller can stop asking for the rest of the run. Each request, the retry and cache hits
    included, is charged to `budget` first; `BudgetExhaustedError` if it is empty."""
    schema = schema_of(model)
    history = list(messages)
    errors: list[str] = []
    for attempt in (1, 2):
        if budget is not None and not budget.spend():
            raise BudgetExhaustedError("request budget used up")
        request = LLMRequest(messages=tuple(history), schema=schema, max_tokens=max_tokens)
        reply = client.complete(request)
        try:
            return Structured(parse_reply(reply, model), attempt, tuple(errors))
        except (ValidationError, ValueError) as exc:
            client.stats.invalid += 1
            error = str(exc).splitlines()[0][:300]
            errors.append(error)
            history += [
                Message("assistant", reply[:2000]),
                Message(
                    "user",
                    f"That reply was not valid: {error}. Reply again with one JSON object "
                    "that matches the schema, and nothing else.",
                ),
            ]
    return Structured(None, 2, tuple(errors))
