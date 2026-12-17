"""Razorpay test-mode keys, read from the environment or a `.env` file.

Concord only ever talks to Razorpay in test mode. A key id that doesn't start with `rzp_test_`
is refused outright, whatever the caller asked for: live keys are out of scope, because Concord
never moves money (ARCHITECTURE.md, "Safety boundaries").
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

TEST_PREFIX = "rzp_test_"
KEY_ID_VAR = "RAZORPAY_KEY_ID"
KEY_SECRET_VAR = "RAZORPAY_KEY_SECRET"


class RazorpayConfigError(ValueError):
    """Keys are missing, malformed, or not test-mode keys."""


@dataclass(frozen=True)
class TestKeys:
    """A test-mode key pair. The secret never appears in `repr` or `str`."""

    __test__ = False  # not a pytest test class

    key_id: str
    key_secret: str = field(repr=False)

    def __post_init__(self) -> None:
        check_test_key(self.key_id)
        if not self.key_secret:
            raise RazorpayConfigError(f"{KEY_SECRET_VAR} is empty")


def check_test_key(key_id: str) -> None:
    """Raise unless `key_id` is a test-mode key id."""
    if not key_id.startswith(TEST_PREFIX) or len(key_id) <= len(TEST_PREFIX):
        # Don't echo the value: if it is a live key, it shouldn't land in logs.
        raise RazorpayConfigError(
            f"{KEY_ID_VAR} must be a test-mode key ({TEST_PREFIX}...); Concord refuses any other"
        )


def read_dotenv(path: Path) -> dict[str, str]:
    """`KEY=VALUE` lines of a `.env` file. Blank lines and `#` comments are skipped, and one
    pair of matching quotes around a value is removed. Nothing is expanded."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if name.startswith("export "):
            name = name[len("export ") :].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[name] = value
    return values


def load_keys(env: Mapping[str, str] | None = None, dotenv: Path | None = Path(".env")) -> TestKeys:
    """Test keys from the environment, falling back to `dotenv` for any variable not set there."""
    environ = os.environ if env is None else env
    file_values = read_dotenv(dotenv) if dotenv is not None else {}
    key_id = environ.get(KEY_ID_VAR) or file_values.get(KEY_ID_VAR, "")
    secret = environ.get(KEY_SECRET_VAR) or file_values.get(KEY_SECRET_VAR, "")
    if not key_id:
        raise RazorpayConfigError(
            f"{KEY_ID_VAR} is not set; add your test-mode keys to .env (see .env.example)"
        )
    return TestKeys(key_id=key_id, key_secret=secret)
