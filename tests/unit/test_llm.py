"""LLM layer: request keys, the reply cache, replay-only mode, structured replies, outages."""

import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from pydantic import BaseModel

from concord.llm import (
    LLMClient,
    LLMRequest,
    LLMUnavailableError,
    Message,
    OllamaProvider,
    ResponseCache,
    ask_structured,
    client_from_env,
    parse_reply,
)
from concord.llm.testing import DownProvider, ScriptedProvider


class Answer(BaseModel):
    verdict: str
    score: int


def _request(text: str = "hello") -> LLMRequest:
    return LLMRequest(messages=(Message("user", text),), schema={"type": "object"})


def test_request_key_is_stable_and_covers_what_changes_the_answer() -> None:
    a = _request()
    assert a.key("ollama", "m") == _request().key("ollama", "m")
    assert a.key("ollama", "m") != a.key("ollama", "other")
    assert a.key("ollama", "m") != _request("hello!").key("ollama", "m")
    assert a.key("ollama", "m") != LLMRequest(a.messages, a.schema, seed=1).key("ollama", "m")


def test_provider_settings_are_part_of_the_cache_key(tmp_path: Path) -> None:
    small, large = OllamaProvider(num_ctx=4096), OllamaProvider(num_ctx=8192)
    request = _request()
    assert request.key("ollama", "m", small.settings) != request.key("ollama", "m", large.settings)

    @dataclass
    class Sized:
        num_ctx: int
        name: str = "sized"
        model: str = "m"

        @property
        def settings(self) -> dict[str, object]:
            return {"num_ctx": self.num_ctx}

        def complete(self, request: LLMRequest) -> str:
            return f"ctx {self.num_ctx}"

    cache = ResponseCache(tmp_path)
    assert LLMClient(Sized(4096), cache).complete(request) == "ctx 4096"
    assert LLMClient(Sized(8192), cache).complete(request) == "ctx 8192"

    here, there = OllamaProvider(host="http://a:11434"), OllamaProvider(host="http://b:11434")
    assert request.key("ollama", "m", here.settings) != request.key("ollama", "m", there.settings)


def test_a_provider_without_settings_still_works() -> None:
    @dataclass
    class Plain:
        name: str = "plain"
        model: str = "m"

        def complete(self, request: LLMRequest) -> str:
            return "ok"

    assert LLMClient(Plain()).complete(_request()) == "ok"


def test_client_caches_replies_by_request(tmp_path: Path) -> None:
    provider = ScriptedProvider(lambda r: '{"verdict": "ok", "score": 1}')
    client = LLMClient(provider, ResponseCache(tmp_path))
    first = client.complete(_request())
    second = client.complete(_request())
    assert first == second
    assert len(provider.requests) == 1
    assert (client.stats.fresh, client.stats.cached) == (1, 1)

    # A new client over the same cache directory replays without asking the provider.
    again = LLMClient(ScriptedProvider(lambda r: "different"), ResponseCache(tmp_path))
    assert again.complete(_request()) == first


def test_replay_only_treats_a_cache_miss_as_the_model_being_down(tmp_path: Path) -> None:
    provider = ScriptedProvider(lambda r: "never asked")
    client = LLMClient(provider, ResponseCache(tmp_path), replay_only=True)
    with pytest.raises(LLMUnavailableError):
        client.complete(_request())
    assert provider.requests == []
    assert client.stats.unavailable == 1


def test_structured_reply_retries_once_with_the_error() -> None:
    replies = iter(['{"verdict": "ok"}', '{"verdict": "ok", "score": 3}'])
    provider = ScriptedProvider(lambda r: next(replies))
    result = ask_structured(LLMClient(provider), [Message("user", "q")], Answer)
    assert result.value == Answer(verdict="ok", score=3)
    assert result.attempts == 2
    assert len(result.errors) == 1
    retry = provider.requests[1].messages
    assert retry[-1].role == "user"
    assert "not valid" in retry[-1].content
    assert provider.requests[0].schema == Answer.model_json_schema()


def test_structured_reply_gives_up_after_two_invalid_replies() -> None:
    client = LLMClient(ScriptedProvider(lambda r: "not json at all"))
    result = ask_structured(client, [Message("user", "q")], Answer)
    assert result.value is None
    assert result.attempts == 2
    assert client.stats.invalid == 2


def test_parse_reply_accepts_a_fenced_block() -> None:
    assert parse_reply('```json\n{"verdict": "x", "score": 2}\n```', Answer).score == 2


def test_outage_raises_unavailable() -> None:
    client = LLMClient(DownProvider())
    with pytest.raises(LLMUnavailableError):
        client.complete(_request())


def test_ollama_provider_reports_an_unreachable_server_as_unavailable() -> None:
    # Port 9 (discard) on localhost has nothing listening.
    provider = OllamaProvider(host="http://127.0.0.1:9", timeout_s=2)
    with pytest.raises(LLMUnavailableError):
        provider.complete(_request())


def test_client_from_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CONCORD_LLM_PROVIDER", "none")
    assert client_from_env(tmp_path) is None
    monkeypatch.setenv("CONCORD_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("CONCORD_LLM_MODEL", "tiny:1b")
    client = client_from_env(tmp_path)
    assert client is not None
    assert client.model == "ollama:tiny:1b"
    monkeypatch.setenv("CONCORD_LLM_PROVIDER", "mystery")
    with pytest.raises(ValueError, match="CONCORD_LLM_PROVIDER"):
        client_from_env(tmp_path)


def test_cache_files_are_plain_json(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path)
    cache.put("ab" + "0" * 62, "p", "m", "reply text")
    files = list(tmp_path.rglob("*.json"))
    assert len(files) == 1
    assert json.loads(files[0].read_text(encoding="utf-8"))["reply"] == "reply text"
    assert cache.get("ab" + "0" * 62) == "reply text"
    assert cache.get("cd" + "0" * 62) is None
