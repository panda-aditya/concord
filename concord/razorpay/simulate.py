"""A simulated settlement for a test-mode run that Razorpay hasn't settled yet.

Test settlements arrive on the account's settlement schedule (ADR-024), and instant settlements
need the feature enabled per account. So that a run can be reported before the real settlement
lands, `simulate` writes a separate dataset whose recon rows are built from what Razorpay
already reports, read-only: each captured payment's amount, fee, GST, method and time, and each
refund's amount and time. Only the settlement itself is made up: its id, its UTR and when it
settled. Those are marked as simulated everywhere they appear: in the ids, in `SIMULATED.json`
and at the top of the report.

The simulated dataset lives in its own directory (`<run>/simulated/` by default), so the real
`recon.json` that `pull` writes is never touched, and the real settlement replaces this one by
running `pull` and `build` on the run directory as usual.
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path

from pydantic import JsonValue

from concord.ingest import IST
from concord.razorpay.api import Json, ReconClient
from concord.razorpay.seeding import Manifest, expected_entities, save_manifest
from concord.razorpay.smoke import MARKER, RECON, SmokeError, write_json

SIMULATED_DIR = "simulated"
WORKING_DAYS = 2
"""T+2 working days: Razorpay's usual schedule for a new account. An assumption, not read from
the account."""
SETTLE_AT = time(10, 0)

SIMULATED_FIELDS = ("settlement_id", "settlement_utr", "settled_at")
REAL_FIELDS = (
    "entity_id", "type", "amount", "fee", "tax", "credit", "debit", "created_at", "order_id",
    "order_receipt", "payment_id", "method",
)  # fmt: skip


@dataclass(frozen=True)
class SimulatedSettlement:
    settlement_id: str
    utr: str
    settled_at: int
    rows: list[Json]


def settle_time(latest: int, working_days: int = WORKING_DAYS) -> int:
    """Unix seconds for 10:00 IST, `working_days` weekdays after the IST day of `latest`."""
    day = datetime.fromtimestamp(latest, IST).date()
    left = working_days
    while left:
        day += timedelta(days=1)
        if day.weekday() < 5:
            left -= 1
    return int(datetime.combine(day, SETTLE_AT, IST).timestamp())


def simulated_ids(run_tag: str) -> tuple[str, str]:
    """A settlement id and UTR for the run, both marked SIM so they can't pass for real ones.
    The UTR has 13 digits so the bank-narration parser reads it like any other."""
    digest = hashlib.sha256(run_tag.encode("utf-8")).hexdigest()
    return f"setl_SIM{digest[:9].upper()}", "SIM" + str(int(digest, 16))[:13]


def _int(value: JsonValue, what: str) -> int:
    if type(value) is not int:
        raise SmokeError(f"{what} is not a whole number of paise or seconds: {value!r}")
    return value


def _row(
    item: Json,
    kind: str,
    *,
    fee: int,
    tax: int,
    credit: int,
    debit: int,
    order_id: str,
    receipt: str,
    payment_id: str | None,
    method: JsonValue,
    settlement: tuple[str, str, int],
) -> Json:
    settlement_id, utr, settled_at = settlement
    return {
        "entity_id": str(item.get("id")),
        "type": kind,
        "debit": debit,
        "credit": credit,
        "amount": _int(item.get("amount"), f"{kind} amount"),
        "currency": "INR",
        "fee": fee,
        "tax": tax,
        "on_hold": False,
        "settled": True,
        "created_at": _int(item.get("created_at"), f"{kind} created_at"),
        "settled_at": settled_at,
        "settlement_id": settlement_id,
        "posted_at": None,
        "credit_type": "default",
        "description": "SIMULATED settlement",
        "notes": None,
        "payment_id": payment_id,
        "settlement_utr": utr,
        "order_id": order_id,
        "order_receipt": receipt,
        "method": method if isinstance(method, str) else None,
        "card_network": None,
        "card_issuer": None,
        "card_type": None,
        "dispute_id": None,
    }


def simulate(client: ReconClient, manifest: Manifest, out: Path) -> SimulatedSettlement:
    """Read the run's payments and refunds from Razorpay and write a dataset in `out` whose
    single settlement holds all of them. Reads only; never writes to Razorpay."""
    expected = expected_entities(manifest)
    if not expected:
        raise SmokeError("no captured payments yet; pay on the checkout page, then run capture")
    settlement_id, utr = simulated_ids(manifest.run_tag)
    found: list[tuple[str, Json, dict[str, JsonValue]]] = []
    for order in manifest.orders:
        captured = {p.id for p in order.captured}
        if order.order_id is None or not captured:
            continue
        for pay in client.order_payments(order.order_id):
            payment_id = str(pay.get("id"))
            if payment_id not in captured:
                continue
            amount = _int(pay.get("amount"), "payment amount")
            fee = _int(pay.get("fee"), f"fee of {payment_id}")
            tax = _int(pay.get("tax"), f"tax of {payment_id}")
            common: dict[str, JsonValue] = {
                "order_id": order.order_id, "receipt": order.receipt, "method": pay.get("method"),
            }  # fmt: skip
            found.append(("payment", pay, {
                **common, "fee": fee, "tax": tax, "credit": amount - fee, "debit": 0,
                "payment_id": None,
            }))  # fmt: skip
            for refund in client.payment_refunds(payment_id):
                if refund.get("status") == "failed":
                    continue
                found.append(("refund", refund, {
                    **common, "fee": 0, "tax": 0, "credit": 0,
                    "debit": _int(refund.get("amount"), "refund amount"),
                    "payment_id": payment_id,
                }))  # fmt: skip
    ids = {str(item.get("id")) for _, item, _ in found}
    missing = sorted(e for e in expected if e not in ids)
    if missing:
        raise SmokeError(f"Razorpay didn't return {', '.join(missing)}; run capture again")
    latest = max(_int(item.get("created_at"), "created_at") for _, item, _ in found)
    settled_at = settle_time(latest)
    rows = [
        _row(
            item,
            kind,
            fee=_int(f["fee"], "fee"),
            tax=_int(f["tax"], "tax"),
            credit=_int(f["credit"], "credit"),
            debit=_int(f["debit"], "debit"),
            order_id=str(f["order_id"]),
            receipt=str(f["receipt"]),
            payment_id=None if f["payment_id"] is None else str(f["payment_id"]),
            method=f["method"],
            settlement=(settlement_id, utr, settled_at),
        )
        for kind, item, f in found
    ]
    rows.sort(key=lambda r: (_int(r["created_at"], "created_at"), str(r["entity_id"])))

    out.mkdir(parents=True, exist_ok=True)
    copy = manifest.model_copy(deep=True)
    copy.settlement_api = {}
    save_manifest(out, copy)
    write_json(out / RECON, {"entity": "collection", "count": len(rows), "items": [*rows]})
    write_json(
        out / MARKER,
        {
            "simulated": True,
            "settlement_id": settlement_id,
            "settlement_utr": utr,
            "settled_at": settled_at,
            "schedule": f"T+{WORKING_DAYS} working days at {SETTLE_AT:%H:%M} IST (assumed)",
            "simulated_fields": [*SIMULATED_FIELDS],
            "from_razorpay": [*REAL_FIELDS],
            "why": "Razorpay hadn't settled the run yet, and instant settlements aren't enabled "
            "on the test account.",
        },
    )
    return SimulatedSettlement(settlement_id, utr, settled_at, rows)
