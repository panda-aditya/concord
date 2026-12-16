"""Adapter for Razorpay Settlement Recon API rows (`GET /v1/settlements/recon/combined`).

Accepts either the API envelope (`{"entity": "collection", "count": n, "items": [...]}`) or a
bare list of items. Amounts are integer paise and timestamps unix seconds, as the API returns
them. The synthetic generator writes the same schema, so one adapter reads both.
"""

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import cast

from pydantic import JsonValue, ValidationError

from concord.ingest.result import Duplicate, IngestResult
from concord.ingest.timeutil import from_unix, to_unix
from concord.models import RazorpayTxn, TxnType

_REQUIRED_INT = ("debit", "credit", "amount", "fee", "tax", "created_at")

API_FIELD_ORDER = (
    "entity_id",
    "type",
    "debit",
    "credit",
    "amount",
    "currency",
    "fee",
    "tax",
    "on_hold",
    "settled",
    "created_at",
    "settled_at",
    "settlement_id",
    "posted_at",
    "credit_type",
    "description",
    "notes",
    "payment_id",
    "settlement_utr",
    "order_id",
    "order_receipt",
    "method",
    "card_network",
    "card_issuer",
    "card_type",
    "dispute_id",
)
"""Field order of a recon item in the API's documented sample; writers follow it."""


def _opt_str(item: Mapping[str, JsonValue], key: str) -> str | None:
    value = item.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError(f"{key} must be a string, got {type(value).__name__}")
    return value


def _req_int(item: Mapping[str, JsonValue], key: str) -> int:
    value = item.get(key)
    # bool is a subclass of int; reject it along with floats and strings.
    if type(value) is not int:
        raise ValueError(f"{key} must be an integer, got {value!r}")
    return value


def _opt_bool(item: Mapping[str, JsonValue], key: str, default: bool) -> bool:
    value = item.get(key)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ValueError(f"{key} must be a JSON boolean, got {value!r}")
    return value


def txn_from_item(item: Mapping[str, JsonValue]) -> RazorpayTxn:
    """Map one recon item to a `RazorpayTxn`. Raises `ValueError` on schema violations."""
    currency = item.get("currency", "INR")
    if currency != "INR":
        raise ValueError(f"unsupported currency {currency!r}; Concord is INR only")
    ints = {key: _req_int(item, key) for key in _REQUIRED_INT}
    settled_at_raw = item.get("settled_at")
    settled_at = None if settled_at_raw is None else from_unix(_req_int(item, "settled_at"))
    entity_id = _opt_str(item, "entity_id")
    settlement_id = _opt_str(item, "settlement_id")
    if entity_id is None or settlement_id is None:
        raise ValueError("entity_id and settlement_id are required")
    return RazorpayTxn(
        entity_id=entity_id,
        type=TxnType(str(item.get("type"))),
        credit=ints["credit"],
        debit=ints["debit"],
        amount=ints["amount"],
        fee=ints["fee"],
        tax=ints["tax"],
        settlement_id=settlement_id,
        settlement_utr=_opt_str(item, "settlement_utr"),
        order_id=_opt_str(item, "order_id"),
        order_receipt=_opt_str(item, "order_receipt"),
        payment_id=_opt_str(item, "payment_id"),
        dispute_id=_opt_str(item, "dispute_id"),
        method=_opt_str(item, "method"),
        credit_type=_opt_str(item, "credit_type"),
        on_hold=_opt_bool(item, "on_hold", default=False),
        settled=_opt_bool(item, "settled", default=settled_at is not None),
        created_at=from_unix(ints["created_at"]),
        settled_at=settled_at,
        raw=dict(item),
    )


def item_from_txn(txn: RazorpayTxn) -> dict[str, JsonValue]:
    """Map a `RazorpayTxn` back to the API item shape.

    Fields Concord doesn't model (e.g. `notes`, `card_network`) are restored from `raw`. Keys
    follow the API's field order; unknown extra keys come last, in their original order.
    """
    item: dict[str, JsonValue] = dict(txn.raw)
    item.update(
        {
            "entity_id": txn.entity_id,
            "type": txn.type.value,
            "debit": txn.debit,
            "credit": txn.credit,
            "amount": txn.amount,
            "currency": "INR",
            "fee": txn.fee,
            "tax": txn.tax,
            "on_hold": txn.on_hold,
            "settled": txn.settled,
            "created_at": to_unix(txn.created_at),
            "settled_at": None if txn.settled_at is None else to_unix(txn.settled_at),
            "settlement_id": txn.settlement_id,
            "credit_type": txn.credit_type,
            "payment_id": txn.payment_id,
            "settlement_utr": txn.settlement_utr,
            "order_id": txn.order_id,
            "order_receipt": txn.order_receipt,
            "method": txn.method,
            "dispute_id": txn.dispute_id,
        }
    )
    ordered = {key: item[key] for key in API_FIELD_ORDER if key in item}
    ordered.update({key: value for key, value in item.items() if key not in ordered})
    return ordered


def _items(data: JsonValue) -> list[JsonValue]:
    if isinstance(data, dict):
        items = data.get("items")
        if not isinstance(items, list):
            raise ValueError("recon envelope has no 'items' array")
        return items
    if isinstance(data, list):
        return data
    raise ValueError("recon JSON must be an envelope object or an array of items")


def parse_recon_items(items: Iterable[JsonValue]) -> IngestResult[RazorpayTxn]:
    kept: list[RazorpayTxn] = []
    seen: dict[str, tuple[int, RazorpayTxn]] = {}
    duplicates: list[Duplicate] = []
    variants: list[RazorpayTxn] = []
    issues: list[str] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            issues.append(f"recon item {index}: not an object")
            continue
        try:
            txn = txn_from_item(item)
        except (ValueError, ValidationError) as exc:
            issues.append(f"recon item {index}: {exc}")
            continue
        found = seen.get(txn.entity_id)
        if found is None:
            seen[txn.entity_id] = (index, txn)
            kept.append(txn)
            continue
        first_index, first = found
        identical = first == txn
        duplicates.append(
            Duplicate(
                kept_id=first.entity_id,
                dropped_id=txn.entity_id,
                identical=identical,
                kept_index=first_index,
                dropped_index=index,
            )
        )
        if not identical:
            issues.append(f"recon entity {txn.entity_id} appears twice with different contents")
            variants.append(txn)
    return IngestResult(records=kept, duplicates=duplicates, issues=issues, variants=variants)


def parse_recon_json(text: str) -> IngestResult[RazorpayTxn]:
    return parse_recon_items(_items(cast(JsonValue, json.loads(text))))


def read_recon_json(path: Path) -> IngestResult[RazorpayTxn]:
    return parse_recon_json(path.read_text(encoding="utf-8"))


def format_recon_json(txns: Iterable[RazorpayTxn]) -> str:
    """Serialise as an API-shaped envelope, deterministically (stable key order, 2-space indent)."""
    items: list[JsonValue] = [item_from_txn(txn) for txn in txns]
    envelope: dict[str, JsonValue] = {"entity": "collection", "count": len(items), "items": items}
    return json.dumps(envelope, indent=2, ensure_ascii=False) + "\n"


def write_recon_json(txns: Iterable[RazorpayTxn], path: Path) -> None:
    path.write_text(format_recon_json(txns), encoding="utf-8", newline="")
