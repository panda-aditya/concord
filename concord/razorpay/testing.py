"""An in-memory stand-in for the Razorpay test-mode API, for tests and offline demos.

It models only what Concord uses: orders, payments made through Checkout (`pay`), capture,
refunds, settlements (`settle`, which a real account does on its own schedule) and the recon
endpoint. Fees follow ADR-004's formula at `fee_bps`, so the rows look like the generator's.
"""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from pydantic import JsonValue

from concord.fees import fee_and_tax
from concord.ingest.timeutil import IST
from concord.razorpay.api import Json, RazorpayError

_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


@dataclass
class _Payment:
    id: str
    order_id: str
    amount: int
    method: str
    status: str
    created_at: int
    fee: int = 0
    tax: int = 0
    settlement_id: str | None = None
    settled_at: int | None = None
    refunded: int = 0


@dataclass
class _Refund:
    id: str
    payment_id: str
    amount: int
    created_at: int
    status: str = "processed"
    receipt: str | None = None
    settlement_id: str | None = None
    settled_at: int | None = None


@dataclass
class FakeRazorpay:
    """A `Transport` backed by memory. `now` is the clock; tests move it forward."""

    key_id: str = "rzp_test_FakeKey00001"
    now: datetime = datetime(2026, 12, 17, 5, 30, tzinfo=UTC)
    fee_bps: int = 200
    gst_percent: int = 18
    settlement_fetch_available: bool = False
    """The settlement fetch endpoints are "coming soon" in test mode."""
    refund_status: str = "processed"
    """Status of the next refunds: `processed`, `pending` or `failed`."""
    lose_next_reply: bool = False
    """Carry out the next write, then fail as if the connection dropped before the reply."""
    orders: dict[str, Json] = field(default_factory=dict[str, Json])
    payments: dict[str, _Payment] = field(default_factory=dict[str, _Payment])
    refunds: dict[str, _Refund] = field(default_factory=dict[str, _Refund])
    settlements: dict[str, tuple[int, str]] = field(default_factory=dict[str, tuple[int, str]])
    """id -> (settled_at, utr)."""
    calls: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    _counter: int = 0

    # -- ids and time ---------------------------------------------------------------------------

    def _id(self, prefix: str) -> str:
        self._counter += 1
        digest = hashlib.sha256(f"fake:{prefix}:{self._counter}".encode()).digest()
        value = int.from_bytes(digest, "big")
        chars: list[str] = []
        for _ in range(14):
            value, digit = divmod(value, 62)
            chars.append(_ALPHABET[digit])
        return prefix + "".join(chars)

    def _ts(self) -> int:
        return int(self.now.timestamp())

    def tick(self, minutes: int = 1) -> None:
        self.now += timedelta(minutes=minutes)

    # -- what Checkout and the settlement cycle do (not API calls) -----------------------------

    def pay(self, order_id: str, method: str = "netbanking", capture: bool = False) -> str:
        """A customer pays the order in full through Checkout. Returns the payment id."""
        order = self.orders[order_id]
        amount = order["amount"]
        assert isinstance(amount, int)
        payment = _Payment(
            id=self._id("pay_"),
            order_id=order_id,
            amount=amount,
            method=method,
            status="captured" if capture else "authorized",
            created_at=self._ts(),
        )
        if capture:
            payment.fee, payment.tax = fee_and_tax(amount, self.fee_bps, self.gst_percent)
        self.payments[payment.id] = payment
        order["status"] = "paid"
        order["amount_paid"] = amount
        order["amount_due"] = 0
        self.tick()
        return payment.id

    def fail_payment(self, order_id: str) -> str:
        """A failed attempt: it shows up in the order's payments but is never settled."""
        payment = _Payment(
            id=self._id("pay_"),
            order_id=order_id,
            amount=int(str(self.orders[order_id]["amount"])),
            method="card",
            status="failed",
            created_at=self._ts(),
        )
        self.payments[payment.id] = payment
        self.tick()
        return payment.id

    def settle(self) -> str | None:
        """Settle every captured payment and refund not settled yet, in one settlement."""
        payments = [
            p for p in self.payments.values() if p.status in ("captured", "refunded")
            and p.settlement_id is None
        ]  # fmt: skip
        refunds = [
            r for r in self.refunds.values() if r.settlement_id is None and r.status != "failed"
        ]
        if not payments and not refunds:
            return None
        settlement_id = self._id("setl_")
        utr = self._id("").lower()[:16]
        stamp = self._ts()
        for p in payments:
            p.settlement_id, p.settled_at = settlement_id, stamp
        for r in refunds:
            r.settlement_id, r.settled_at = settlement_id, stamp
        self.settlements[settlement_id] = (stamp, utr)
        self.tick()
        return settlement_id

    # -- the API --------------------------------------------------------------------------------

    def request(
        self,
        method: str,
        path: str,
        query: Mapping[str, str | int] | None = None,
        body: Json | None = None,
    ) -> Json:
        self.calls.append((method, path))
        reply = self._route(method, path, query, body)
        if method == "POST" and self.lose_next_reply:
            self.lose_next_reply = False
            raise RazorpayError(0, "UNREACHABLE", "connection dropped before the reply")
        return reply

    def _route(
        self,
        method: str,
        path: str,
        query: Mapping[str, str | int] | None,
        body: Json | None,
    ) -> Json:
        parts = path.strip("/").split("/")
        if method == "GET" and parts == ["v1", "orders"]:
            receipt = (query or {}).get("receipt")
            items: list[JsonValue] = [
                dict(o) for o in self.orders.values() if receipt is None or o["receipt"] == receipt
            ]
            return {"entity": "collection", "count": len(items), "items": items}
        if method == "POST" and parts == ["v1", "orders"]:
            return self._create_order(body or {})
        if (
            method == "GET"
            and len(parts) == 4
            and parts[::3] == ["v1", "payments"]
            and (parts[1] == "orders")
        ):
            return self._order_payments(parts[2])
        if method == "POST" and len(parts) == 4 and parts[:2] == ["v1", "payments"]:
            if parts[3] == "capture":
                return self._capture(parts[2], body or {})
            if parts[3] == "refund":
                return self._refund(parts[2], body or {})
        if method == "GET" and len(parts) == 4 and parts[::3] == ["v1", "refunds"]:
            return self._payment_refunds(parts[2])
        if method == "GET" and parts == ["v1", "settlements", "recon", "combined"]:
            return self._recon(query or {})
        if method == "GET" and len(parts) == 3 and parts[:2] == ["v1", "settlements"]:
            return self._settlement(parts[2])
        raise RazorpayError(404, "NOT_FOUND", f"{method} {path} isn't modelled by the fake")

    def _create_order(self, body: Json) -> Json:
        amount = body.get("amount")
        if not isinstance(amount, int) or amount < 100:
            raise RazorpayError(400, "BAD_REQUEST_ERROR", "amount must be at least 100 paise")
        order_id = self._id("order_")
        order: Json = {
            "id": order_id,
            "entity": "order",
            "amount": amount,
            "amount_paid": 0,
            "amount_due": amount,
            "currency": "INR",
            "receipt": body.get("receipt"),
            "status": "created",
            "attempts": 0,
            "notes": body.get("notes") or [],
            "created_at": self._ts(),
        }
        self.orders[order_id] = order
        self.tick()
        return dict(order)

    def _payment_json(self, p: _Payment) -> Json:
        return {
            "id": p.id,
            "entity": "payment",
            "amount": p.amount,
            "currency": "INR",
            "status": p.status,
            "order_id": p.order_id,
            "method": p.method,
            "amount_refunded": p.refunded,
            "captured": p.status in ("captured", "refunded"),
            "fee": p.fee if p.status != "authorized" else None,
            "tax": p.tax if p.status != "authorized" else None,
            "created_at": p.created_at,
        }

    def _order_payments(self, order_id: str) -> Json:
        if order_id not in self.orders:
            raise RazorpayError(400, "BAD_REQUEST_ERROR", "The id provided does not exist")
        items: list[JsonValue] = [
            self._payment_json(p) for p in self.payments.values() if p.order_id == order_id
        ]
        return {"entity": "collection", "count": len(items), "items": items}

    def _capture(self, payment_id: str, body: Json) -> Json:
        p = self.payments.get(payment_id)
        if p is None:
            raise RazorpayError(400, "BAD_REQUEST_ERROR", "The id provided does not exist")
        if p.status != "authorized":
            raise RazorpayError(
                400, "BAD_REQUEST_ERROR", "This payment has already been captured"
                if p.status == "captured" else f"payment is {p.status}"
            )  # fmt: skip
        if body.get("amount") != p.amount:
            raise RazorpayError(400, "BAD_REQUEST_ERROR", "Capture amount must equal the amount")
        p.status = "captured"
        p.fee, p.tax = fee_and_tax(p.amount, self.fee_bps, self.gst_percent)
        self.tick()
        return self._payment_json(p)

    def _refund(self, payment_id: str, body: Json) -> Json:
        p = self.payments.get(payment_id)
        if p is None or p.status not in ("captured", "refunded"):
            raise RazorpayError(400, "BAD_REQUEST_ERROR", "Only captured payments can be refunded")
        amount = body.get("amount", p.amount - p.refunded)
        if not isinstance(amount, int) or not 100 <= amount <= p.amount - p.refunded:
            raise RazorpayError(400, "BAD_REQUEST_ERROR", "Refund amount is invalid")
        receipt = body.get("receipt")
        if receipt is not None and any(
            r.payment_id == p.id and r.receipt == receipt for r in self.refunds.values()
        ):
            raise RazorpayError(400, "BAD_REQUEST_ERROR", "Refund receipt is already used")
        refund = _Refund(
            id=self._id("rfnd_"),
            payment_id=p.id,
            amount=amount,
            created_at=self._ts(),
            status=self.refund_status,
            receipt=receipt if isinstance(receipt, str) else None,
        )
        self.refunds[refund.id] = refund
        if refund.status != "failed":
            p.refunded += amount
            if p.refunded == p.amount:
                p.status = "refunded"
        self.tick()
        return self._refund_json(refund)

    def _refund_json(self, refund: _Refund) -> Json:
        return {
            "id": refund.id,
            "entity": "refund",
            "amount": refund.amount,
            "currency": "INR",
            "payment_id": refund.payment_id,
            "receipt": refund.receipt,
            "status": refund.status,
            "created_at": refund.created_at,
        }

    def _payment_refunds(self, payment_id: str) -> Json:
        if payment_id not in self.payments:
            raise RazorpayError(400, "BAD_REQUEST_ERROR", "The id provided does not exist")
        items: list[JsonValue] = [
            self._refund_json(r) for r in self.refunds.values() if r.payment_id == payment_id
        ]
        return {"entity": "collection", "count": len(items), "items": items}

    def _recon_rows(self) -> list[tuple[int, Json]]:
        rows: list[tuple[int, Json]] = []
        for p in self.payments.values():
            if p.settlement_id is None or p.settled_at is None:
                continue
            order = self.orders[p.order_id]
            rows.append((p.settled_at, self._row(
                p.id, "payment", p.amount, credit=p.amount - p.fee, debit=0, fee=p.fee,
                tax=p.tax, created_at=p.created_at, settled_at=p.settled_at,
                settlement_id=p.settlement_id, order_id=p.order_id,
                receipt=order.get("receipt"), payment_id=None, method=p.method,
            )))  # fmt: skip
        for r in self.refunds.values():
            if r.settlement_id is None or r.settled_at is None:
                continue
            p = self.payments[r.payment_id]
            order = self.orders[p.order_id]
            rows.append((r.settled_at, self._row(
                r.id, "refund", r.amount, credit=0, debit=r.amount, fee=0, tax=0,
                created_at=r.created_at, settled_at=r.settled_at, settlement_id=r.settlement_id,
                order_id=p.order_id, receipt=order.get("receipt"), payment_id=p.id,
                method=p.method,
            )))  # fmt: skip
        rows.sort(key=lambda row: (row[0], str(row[1]["entity_id"])))
        return rows

    def _row(
        self,
        entity_id: str,
        kind: str,
        amount: int,
        *,
        credit: int,
        debit: int,
        fee: int,
        tax: int,
        created_at: int,
        settled_at: int,
        settlement_id: str,
        order_id: str,
        receipt: JsonValue,
        payment_id: str | None,
        method: str,
    ) -> Json:
        return {
            "entity_id": entity_id,
            "type": kind,
            "debit": debit,
            "credit": credit,
            "amount": amount,
            "currency": "INR",
            "fee": fee,
            "tax": tax,
            "on_hold": False,
            "settled": True,
            "created_at": created_at,
            "settled_at": settled_at,
            "settlement_id": settlement_id,
            "posted_at": None,
            "credit_type": "default",
            "description": None,
            "notes": None,
            "payment_id": payment_id,
            "settlement_utr": self.settlements[settlement_id][1],
            "order_id": order_id,
            "order_receipt": receipt,
            "method": method,
            "card_network": None,
            "card_issuer": None,
            "card_type": None,
            "dispute_id": None,
        }

    def _recon(self, query: Mapping[str, str | int]) -> Json:
        try:
            day = date(int(query["year"]), int(query["month"]), int(query.get("day", 1)))
        except (KeyError, ValueError) as exc:
            raise RazorpayError(400, "BAD_REQUEST_ERROR", "year and month are required") from exc
        count = int(query.get("count", 10))
        skip = int(query.get("skip", 0))
        on_day = [
            row for stamp, row in self._recon_rows()
            if datetime.fromtimestamp(stamp, IST).date() == day
        ]  # fmt: skip
        page: list[JsonValue] = list(on_day[skip : skip + count])
        return {"entity": "collection", "count": len(page), "items": page}

    def _settlement(self, settlement_id: str) -> Json:
        if not self.settlement_fetch_available:
            raise RazorpayError(400, "BAD_REQUEST_ERROR", "The requested URL was not found")
        if settlement_id not in self.settlements:
            raise RazorpayError(400, "BAD_REQUEST_ERROR", "The id provided does not exist")
        stamp, utr = self.settlements[settlement_id]
        rows = [row for _, row in self._recon_rows() if row["settlement_id"] == settlement_id]
        net = sum(int(str(r["credit"])) - int(str(r["debit"])) for r in rows)
        return {
            "id": settlement_id,
            "entity": "settlement",
            "amount": net,
            "status": "processed",
            "fees": sum(int(str(r["fee"])) for r in rows),
            "tax": sum(int(str(r["tax"])) for r in rows),
            "utr": utr,
            "created_at": stamp,
        }
