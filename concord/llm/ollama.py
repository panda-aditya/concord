"""Local models through Ollama's HTTP API (`/api/chat`), with output constrained to a schema."""

import http.client
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import cast

from concord.llm.client import LLMRequest, LLMUnavailableError

DEFAULT_HOST = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen3.5:9b"


@dataclass(frozen=True)
class OllamaProvider:
    model: str = DEFAULT_MODEL
    host: str = DEFAULT_HOST
    timeout_s: float = 120.0
    """Per request. The first request also loads the model, which can take a while on a cold
    start; `warm_up` does that up front."""
    num_ctx: int = 8192
    name: str = "ollama"

    @property
    def settings(self) -> dict[str, object]:
        # The host too: the same model tag on two servers may be two different models.
        return {"num_ctx": self.num_ctx, "host": self.host.rstrip("/")}

    def _post(self, path: str, body: dict[str, object], timeout: float) -> dict[str, object]:
        request = urllib.request.Request(
            self.host.rstrip("/") + path,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", "replace")[:300]
            except (http.client.HTTPException, OSError):
                detail = "(the error body was cut off)"
            raise LLMUnavailableError(f"ollama returned HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            raise LLMUnavailableError(f"ollama at {self.host} is not answering: {exc}") from exc
        except http.client.HTTPException as exc:
            # IncompleteRead and friends: the connection dropped part way through the reply.
            raise LLMUnavailableError(f"ollama's reply was cut off: {exc!r}") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise LLMUnavailableError(f"ollama sent a reply that isn't JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise LLMUnavailableError("ollama sent an unexpected reply")
        return cast(dict[str, object], data)

    def warm_up(self, timeout_s: float = 600.0) -> None:
        """Load the model into memory (an empty prompt does that without generating)."""
        self._post("/api/generate", {"model": self.model, "prompt": "", "stream": False}, timeout_s)

    def complete(self, request: LLMRequest) -> str:
        body: dict[str, object] = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "format": request.schema,
            "stream": False,
            "think": False,
            "options": {
                "temperature": request.temperature,
                "seed": request.seed,
                "num_predict": request.max_tokens,
                "num_ctx": self.num_ctx,
            },
        }
        data = self._post("/api/chat", body, self.timeout_s)
        message = data.get("message")
        if not isinstance(message, dict):
            raise LLMUnavailableError(f"ollama reply has no message: {str(data)[:200]}")
        content = message.get("content")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        if not isinstance(content, str):
            raise LLMUnavailableError("ollama reply has no text")
        return content
