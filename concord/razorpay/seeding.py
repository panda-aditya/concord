"""Seeding a Razorpay test-mode account, step by step, with a manifest that makes every step
resumable.

1. `plan` writes the manifest: which orders to create, their amounts, and what happens to each
   (paid, fully refunded, partly refunded, or left unpaid).
2. `create_orders` creates the orders through the Orders API.
3. A person (or a browser driven for them) pays each order on the local Checkout page that
   `checkout_page` renders, with Razorpay's test payment methods. Test mode needs no real money,
   and the API has no reliable way to make a payment without Checkout (ADR-024).
4. `capture_and_refund` captures authorized payments and issues the planned refunds.

Every step records what it did in the manifest before moving on, so a step that is run again
skips what is already done instead of repeating it.
"""

import html
import json
import random
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from concord.razorpay.api import Json, ReconClient, TestModeSeeder
from concord.razorpay.keys import check_test_key

MANIFEST = "manifest.json"
MANIFEST_VERSION = 1
CHECKOUT_PAGE = "checkout.html"
MAX_TAG = 20
MAX_RECEIPT = 40
"""Razorpay's limit on an order's or refund's receipt."""

_PRICES_RUPEES = (199, 299, 499, 799, 999, 1499, 1999, 2499)


class Plan(StrEnum):
    PAY = "pay"
    FULL_REFUND = "full_refund"
    PARTIAL_REFUND = "partial_refund"
    LEAVE_UNPAID = "leave_unpaid"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SeedPayment(_Model):
    id: str
    amount: int
    status: str
    method: str | None = None


class SeedRefund(_Model):
    id: str
    payment_id: str
    amount: int
    status: str
    """`pending`, `processed` or `failed`, as Razorpay last reported it."""

    @property
    def live(self) -> bool:
        """A failed refund returned nothing and never reaches a settlement."""
        return self.status != "failed"


class SeedOrder(_Model):
    n: int = Field(ge=1)
    receipt: str
    amount: int = Field(ge=100)
    plan: Plan
    refund_amount: int = 0
    order_id: str | None = None
    created_at: int | None = None
    """Unix seconds, from the Orders API."""
    payments: list[SeedPayment] = Field(default_factory=list[SeedPayment])
    refunds: list[SeedRefund] = Field(default_factory=list[SeedRefund])

    @property
    def ledger_id(self) -> str:
        return f"L-{self.receipt.removeprefix('INV-')}"

    @property
    def captured(self) -> list[SeedPayment]:
        return [p for p in self.payments if p.status in ("captured", "refunded")]

    @property
    def live_refunds(self) -> list[SeedRefund]:
        return [r for r in self.refunds if r.live]


class Manifest(_Model):
    version: int = MANIFEST_VERSION
    run_tag: str
    seed: int
    key_id: str
    """The test key id the orders were created with (public; never the secret)."""
    orders: list[SeedOrder]
    settlement_api: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])
    """What `GET /v1/settlements/:id` returned for each settlement pulled, or its error."""

    @field_validator("key_id")
    @classmethod
    def _test_key(cls, value: str) -> str:
        check_test_key(value)
        return value

    def order(self, order_id: str) -> SeedOrder | None:
        return next((o for o in self.orders if o.order_id == order_id), None)


def plan(run_tag: str, seed: int, n_orders: int, key_id: str) -> Manifest:
    """A deterministic plan for `n_orders` orders (at least 4): mostly paid, one fully
    refunded, one partly refunded, and the last left unpaid."""
    if not 4 <= n_orders <= 100:
        raise ValueError(
            "plan 4 to 100 orders (at least: paid, fully refunded, partly refunded, unpaid)"
        )
    if not (run_tag.isascii() and run_tag.isalnum() and len(run_tag) <= MAX_TAG):
        raise ValueError(f"run_tag must be 1 to {MAX_TAG} ASCII letters and digits")
    r = random.Random(f"concord:razorpay-seed:{seed}")
    orders: list[SeedOrder] = []
    for n in range(1, n_orders + 1):
        if r.random() < 0.7:
            amount = r.choice(_PRICES_RUPEES) * 100
        else:
            amount = r.randint(150, 4_999) * 100 + r.choice((0, 0, 50, 99))
        if n == 2:
            kind, refund = Plan.FULL_REFUND, amount
        elif n == 3:
            kind, refund = Plan.PARTIAL_REFUND, max(100, amount // 3 // 100 * 100)
        elif n == n_orders:
            kind, refund = Plan.LEAVE_UNPAID, 0
        else:
            kind, refund = Plan.PAY, 0
        orders.append(
            SeedOrder(
                n=n,
                receipt=f"INV-{run_tag}{n:03d}",
                amount=amount,
                plan=kind,
                refund_amount=refund,
            )
        )
    return Manifest(run_tag=run_tag, seed=seed, key_id=key_id, orders=orders)


def load_manifest(directory: Path) -> Manifest:
    path = directory / MANIFEST
    if not path.is_file():
        raise FileNotFoundError(f"{path} not found; start with `concord razorpay seed`")
    return Manifest.model_validate_json(path.read_text(encoding="utf-8"))


def save_manifest(directory: Path, manifest: Manifest) -> None:
    """Written to a temporary file and moved into place, so a crash never leaves half a file."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / MANIFEST
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(manifest.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    tmp.replace(path)


def _int(value: JsonValue, what: str) -> int:
    if type(value) is not int:
        raise ValueError(f"{what} isn't an integer: {value!r}")
    return value


def _str(value: JsonValue, what: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{what} isn't a string: {value!r}")
    return value


def create_orders(
    client: ReconClient, seeder: TestModeSeeder, manifest: Manifest, directory: Path
) -> list[str]:
    """Create the orders not created yet, saving the manifest after each one.

    An order whose reply was lost (the process stopped, or the connection dropped) may exist on
    Razorpay without its id here, so each is looked up by receipt first and adopted if it's
    the same order.
    """
    log: list[str] = []
    for order in manifest.orders:
        if order.order_id is not None:
            continue
        existing = client.orders_by_receipt(order.receipt)
        if len(existing) > 1:
            raise ValueError(f"{len(existing)} orders on the account carry {order.receipt}")
        if existing:
            reply = existing[0]
            verb = "found"
        else:
            reply = seeder.create_order(
                order.amount,
                order.receipt,
                {"concord_run": manifest.run_tag, "plan": order.plan.value},
            )
            verb = "created"
        if reply.get("amount") != order.amount or reply.get("receipt") != order.receipt:
            raise ValueError(f"the order for {order.receipt} isn't the one planned: {reply}")
        order.order_id = _str(reply.get("id"), "order id")
        order.created_at = _int(reply.get("created_at"), "order created_at")
        save_manifest(directory, manifest)
        log.append(f"{verb} {order.order_id} for {order.receipt} ({order.amount} paise)")
    return log


def checkout_page(manifest: Manifest) -> str:
    """A local page with a Pay button per order, using Razorpay Checkout in test mode.

    It carries the public key id only. Pay with Razorpay's test methods (for example Netbanking,
    any bank, then "Success"); no real money moves in test mode.
    """
    check_test_key(manifest.key_id)
    rows: list[str] = []
    payable: list[dict[str, JsonValue]] = []
    for order in manifest.orders:
        if order.order_id is None:
            continue
        action = (
            "<em>leave unpaid</em>"
            if order.plan is Plan.LEAVE_UNPAID
            else f'<button data-order="{html.escape(order.order_id)}">Pay</button>'
        )
        rows.append(
            "<tr>"
            f"<td>{html.escape(order.receipt)}</td>"
            f"<td><code>{html.escape(order.order_id)}</code></td>"
            f"<td>{order.amount // 100}.{order.amount % 100:02d}</td>"
            f"<td>{html.escape(order.plan.value)}</td>"
            f"<td>{action}</td>"
            f'<td id="r-{html.escape(order.order_id)}"></td>'
            "</tr>"
        )
        if order.plan is not Plan.LEAVE_UNPAID:
            payable.append(
                {"order_id": order.order_id, "amount": order.amount, "receipt": order.receipt}
            )
    config = json.dumps({"key": manifest.key_id, "orders": payable}).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Concord test-mode checkout ({html.escape(manifest.run_tag)})</title>
<style>
body {{ font: 15px/1.5 system-ui, sans-serif; margin: 2rem auto; max-width: 56rem; }}
table {{ border-collapse: collapse; width: 100%; }}
td, th {{ border-bottom: 1px solid #ddd; padding: .4rem .6rem; text-align: left; }}
.note {{ background: #fff6d6; padding: .6rem .8rem; border-radius: 4px; }}
</style>
</head>
<body>
<h1>Concord test-mode checkout</h1>
<p class="note">Razorpay <strong>test mode</strong>: no real money moves. Pay each order with a
test method, for example Netbanking, any bank, then <em>Success</em>. Then run
<code>concord razorpay capture</code>.</p>
<table>
<thead><tr><th>Receipt</th><th>Order</th><th>Amount (&#8377;)</th><th>Plan</th><th></th>
<th>Result</th></tr></thead>
<tbody>
{"".join(rows)}
</tbody>
</table>
<script src="https://checkout.razorpay.com/v1/checkout.js"></script>
<script>
const CONFIG = {config};
for (const button of document.querySelectorAll("button[data-order]")) {{
  const order = CONFIG.orders.find(o => o.order_id === button.dataset.order);
  button.addEventListener("click", () => {{
    const cell = document.getElementById("r-" + order.order_id);
    const checkout = new Razorpay({{
      key: CONFIG.key,
      order_id: order.order_id,
      amount: order.amount,
      currency: "INR",
      name: "Concord test run",
      description: order.receipt,
      handler: r => {{
        cell.textContent = "paid " + r.razorpay_payment_id;
        button.disabled = true;
      }},
    }});
    checkout.on("payment.failed", r => {{ cell.textContent = "failed: " + r.error.description; }});
    checkout.open();
  }});
}}
</script>
</body>
</html>
"""


def _payment(item: Json) -> SeedPayment:
    method = item.get("method")
    return SeedPayment(
        id=_str(item.get("id"), "payment id"),
        amount=_int(item.get("amount"), "payment amount"),
        status=_str(item.get("status"), "payment status"),
        method=method if isinstance(method, str) else None,
    )


def _refund(item: Json, payment_id: str) -> SeedRefund:
    return SeedRefund(
        id=_str(item.get("id"), "refund id"),
        payment_id=payment_id,
        amount=_int(item.get("amount"), "refund amount"),
        status=_str(item.get("status"), "refund status"),
    )


def capture_and_refund(
    client: ReconClient, seeder: TestModeSeeder, manifest: Manifest, directory: Path
) -> list[str]:
    """Record each order's payments, capture authorized ones, then issue the planned refunds.

    What has been refunded is read back from Razorpay each time, not from the manifest, so a
    refund whose reply was lost is found instead of issued again, and a refund that failed is
    issued again instead of counted.
    """
    log: list[str] = []
    for order in manifest.orders:
        if order.order_id is None:
            continue
        payments = [_payment(item) for item in client.order_payments(order.order_id)]
        for p in payments:
            if p.status == "authorized":
                reply = seeder.capture(p.id, p.amount)
                p.status = _str(reply.get("status"), "payment status")
                log.append(f"captured {p.id} ({p.amount} paise) for {order.receipt}")
        order.payments = sorted(payments, key=lambda p: p.id)
        order.refunds = sorted(
            (_refund(item, p.id) for p in order.captured for item in client.payment_refunds(p.id)),
            key=lambda r: r.id,
        )
        save_manifest(directory, manifest)
        for r in order.refunds:
            if not r.live:
                log.append(f"warning: refund {r.id} for {order.receipt} failed")
        captured = order.captured
        if order.plan is Plan.LEAVE_UNPAID:
            if captured:
                log.append(f"warning: {order.receipt} was meant to stay unpaid but was paid")
            continue
        if not captured:
            log.append(f"{order.receipt}: no captured payment yet; pay it on the checkout page")
            continue
        if len(captured) > 1:
            log.append(f"warning: {order.receipt} has {len(captured)} captured payments")
        refunded = sum(r.amount for r in order.live_refunds)
        if order.refund_amount and refunded < order.refund_amount:
            payment = captured[0]
            amount = order.refund_amount - refunded
            receipt = f"R-{order.receipt}-{len(order.refunds) + 1}"
            reply = seeder.refund(payment.id, amount, receipt)
            order.refunds.append(_refund(reply, payment.id))
            save_manifest(directory, manifest)
            log.append(f"refunded {amount} paise of {payment.id} for {order.receipt}")
    return log


def expected_entities(manifest: Manifest) -> dict[str, str]:
    """Recon entity id -> receipt, for every captured payment and refund this run made."""
    expected: dict[str, str] = {}
    for order in manifest.orders:
        for p in order.captured:
            expected[p.id] = order.receipt
        for r in order.live_refunds:
            expected[r.id] = order.receipt
    return expected
