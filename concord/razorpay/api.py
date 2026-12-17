"""A thin Razorpay REST client, split by what it may do.

- `ReconClient` only reads: recon rows, an order's payments, a settlement. It is what the
  reconciliation side uses, and it has no method that creates or changes anything.
- `TestModeSeeder` creates test orders, captures test payments and issues test refunds. It
  exists only to seed a test-mode account, and refuses a transport whose key isn't a test key.

Both talk through a `Transport`, so tests and demos can swap in a fake (`concord.razorpay.testing`).
"""

import base64
import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Protocol, cast

from pydantic import JsonValue

from concord.razorpay.keys import TestKeys, check_test_key

API_BASE = "https://api.razorpay.com"
RECON_PAGE_SIZE = 1000
"""The API's maximum `count` for the recon endpoint."""

type Json = dict[str, JsonValue]


class RazorpayError(Exception):
    """The API answered with an error, or couldn't be reached (`status` 0)."""

    def __init__(self, status: int, code: str, description: str) -> None:
        super().__init__(f"Razorpay {status} {code}: {description}")
        self.status = status
        self.code = code
        self.description = description


class Transport(Protocol):
    @property
    def key_id(self) -> str: ...

    def request(
        self,
        method: str,
        path: str,
        query: Mapping[str, str | int] | None = None,
        body: Json | None = None,
    ) -> Json: ...


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """Refuse redirects: urllib would send the Basic credentials on to the new location."""

    def redirect_request(self, *args: object, **kwargs: object) -> None:
        del args, kwargs
        return None


_OPENER = urllib.request.build_opener(_NoRedirects())


@dataclass(frozen=True)
class HttpTransport:
    """HTTPS with Basic auth, as the Razorpay API expects."""

    keys: TestKeys
    base_url: str = API_BASE
    timeout_s: float = 30.0

    @property
    def key_id(self) -> str:
        return self.keys.key_id

    def request(
        self,
        method: str,
        path: str,
        query: Mapping[str, str | int] | None = None,
        body: Json | None = None,
    ) -> Json:
        url = self.base_url.rstrip("/") + path
        if query:
            url += "?" + urllib.parse.urlencode({k: str(v) for k, v in query.items()})
        token = base64.b64encode(f"{self.keys.key_id}:{self.keys.key_secret}".encode()).decode()
        headers = {"Authorization": f"Basic {token}", "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with _OPENER.open(request, timeout=self.timeout_s) as response:
                payload = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            if 300 <= exc.code < 400:
                raise RazorpayError(exc.code, "REDIRECT", "redirects are refused") from exc
            raise _api_error(exc.code, _read_error_body(exc)) from exc
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            raise RazorpayError(0, "UNREACHABLE", str(exc)) from exc
        except http.client.HTTPException as exc:
            raise RazorpayError(0, "CUT_OFF", repr(exc)) from exc
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise RazorpayError(0, "NOT_JSON", str(exc)) from exc
        if not isinstance(parsed, dict):
            raise RazorpayError(0, "NOT_OBJECT", "the reply isn't a JSON object")
        return cast(Json, parsed)


def _read_error_body(exc: urllib.error.HTTPError) -> str:
    try:
        return exc.read().decode("utf-8", "replace")
    except (http.client.HTTPException, OSError):
        return ""


def _api_error(status: int, text: str) -> RazorpayError:
    """Razorpay errors look like `{"error": {"code": ..., "description": ...}}`."""
    code, description = "HTTP_ERROR", text[:300]
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return RazorpayError(status, code, description)
    if isinstance(parsed, dict):
        error = cast(Json, parsed).get("error")
        if isinstance(error, dict):
            code = str(error.get("code") or code)
            description = str(error.get("description") or description)
    return RazorpayError(status, code, description)


def _items(collection: Json) -> list[Json]:
    items = collection.get("items")
    if not isinstance(items, list):
        raise RazorpayError(0, "BAD_COLLECTION", "expected a collection with an items list")
    out: list[Json] = []
    for item in items:
        if not isinstance(item, dict):
            raise RazorpayError(0, "BAD_COLLECTION", "a collection item isn't an object")
        out.append(item)
    return out


class ReconClient:
    """Read-only access to what reconciliation needs."""

    def __init__(self, transport: Transport) -> None:
        self._transport = transport

    def _get(self, path: str, query: Mapping[str, str | int] | None = None) -> Json:
        return self._transport.request("GET", path, query)

    def recon_combined(self, day: date, count: int = RECON_PAGE_SIZE) -> list[Json]:
        """Every row `GET /v1/settlements/recon/combined` returns for one (IST) day.

        Fetches one page. The docs leave unclear whether `count` and `skip` count rows or
        settlements (DOMAIN.md, to verify), and paging by the wrong unit skips or repeats rows,
        so a page that could have been cut short under either reading is an error instead of a
        guess. A smoke run's few dozen rows are far below the limit.
        """
        if not 1 <= count <= RECON_PAGE_SIZE:
            raise ValueError(f"count must be 1 to {RECON_PAGE_SIZE}")
        rows = _items(
            self._get(
                "/v1/settlements/recon/combined",
                {"year": day.year, "month": day.month, "day": day.day, "count": count, "skip": 0},
            )
        )
        settlements = {str(row.get("settlement_id")) for row in rows}
        if len(rows) >= count or len(settlements) >= count:
            raise RazorpayError(
                0, "MAYBE_TRUNCATED", f"{day}: {len(rows)} rows may be only the first page"
            )
        return rows

    def order_payments(self, order_id: str) -> list[Json]:
        return _items(self._get(f"/v1/orders/{_path_id(order_id)}/payments"))

    def orders_by_receipt(self, receipt: str) -> list[Json]:
        """Orders carrying this receipt (`GET /v1/orders?receipt=`)."""
        return _items(self._get("/v1/orders", {"receipt": receipt, "count": 100}))

    def payment_refunds(self, payment_id: str) -> list[Json]:
        """A payment's refunds, whatever their status (`GET /v1/payments/:id/refunds`)."""
        return _items(self._get(f"/v1/payments/{_path_id(payment_id)}/refunds", {"count": 100}))

    def settlement(self, settlement_id: str) -> Json:
        """`GET /v1/settlements/:id`. Documented as "coming soon" in test mode, so callers should
        expect a `RazorpayError`."""
        return self._get(f"/v1/settlements/{_path_id(settlement_id)}")


class TestModeSeeder:
    """Creates test-mode orders, captures and refunds. Refuses anything but a test key."""

    __test__ = False  # not a pytest test class

    def __init__(self, transport: Transport) -> None:
        check_test_key(transport.key_id)
        self._transport = transport

    def create_order(self, amount: int, receipt: str, notes: dict[str, str]) -> Json:
        body: Json = {"amount": amount, "currency": "INR", "receipt": receipt, "notes": {**notes}}
        return self._transport.request("POST", "/v1/orders", body=body)

    def capture(self, payment_id: str, amount: int) -> Json:
        body: Json = {"amount": amount, "currency": "INR"}
        return self._transport.request(
            "POST", f"/v1/payments/{_path_id(payment_id)}/capture", body=body
        )

    def refund(self, payment_id: str, amount: int, receipt: str) -> Json:
        body: Json = {"amount": amount, "receipt": receipt}
        return self._transport.request(
            "POST", f"/v1/payments/{_path_id(payment_id)}/refund", body=body
        )


def _path_id(value: str) -> str:
    """Ids go into URL paths; anything but Razorpay's id alphabet is refused."""
    if not value or not all(c.isascii() and (c.isalnum() or c == "_") for c in value):
        raise ValueError(f"not a Razorpay id: {value!r}")
    return value
