"""The test-mode smoke run: pull the real recon rows, build the other two sources around them,
and push everything through the same pipeline as the synthetic datasets.

- `pull` waits until every payment and refund the seeding made is in a settlement with a UTR,
  then writes `recon.json` with the settlements that hold them (whole settlements, so their
  totals stay intact, including rows from other activity on the account).
- `build` writes `ledger.csv` from the manifest (the merchant's books), `bank.csv` synthesised
  from the settlements with the generator's bank noise (the test payout is stubbed), and
  `truth.json`; then runs the matcher, scores it, and writes `report.md`.
"""

import json
import math
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import cast

from pydantic import JsonValue

from concord.eval.metrics import RunMetrics, check_coverage, evaluate
from concord.eval.report import rupees
from concord.eval.score import format_bps
from concord.fees import fee_and_tax
from concord.ingest import (
    IST,
    format_bank_csv,
    format_ledger_csv,
    format_rupees,
    from_unix,
    parse_recon_json,
)
from concord.ingest.settlements import derive_settlements
from concord.match import MatchConfig, inputs_from_texts, run_matcher
from concord.match.pipeline import MatchResult
from concord.models import (
    ExceptionCategory,
    LedgerEntry,
    LedgerStatus,
    Loop,
    RazorpayTxn,
    RecordKind,
    RecordRef,
    Settlement,
    TxnType,
)
from concord.razorpay.api import Json, RazorpayError, ReconClient
from concord.razorpay.seeding import (
    Manifest,
    Plan,
    expected_entities,
    load_manifest,
    save_manifest,
)
from concord.synth import GENERATOR_VERSION, SynthConfig, bank_for_settlements, preset_config
from concord.synth.truth import Truth, TruthException, TruthMatch, TruthMeta

RECON = "recon.json"
RECON_ALL = "recon_all.json"
REPORT = "report.md"
MARKER = "SIMULATED.json"
"""Written by `concord razorpay simulate` next to a dataset whose settlement is made up."""
MAX_DAYS = 31
GST_PERCENT = 18
SMOKE_PRESET = "razorpay-test"


class SmokeError(Exception):
    """The run can't continue: rows are missing, or the manifest is incomplete."""


def _ist_day(unix: int) -> date:
    return datetime.fromtimestamp(unix, IST).date()


@dataclass(frozen=True)
class PullResult:
    kept: list[Json]
    fetched: int
    missing: dict[str, str]
    """Expected entity id -> receipt, for what isn't in a processed settlement yet."""


def _pull_once(client: ReconClient, manifest: Manifest, today: date) -> PullResult:
    created = [o.created_at for o in manifest.orders if o.created_at is not None]
    if not created:
        raise SmokeError("no orders were created; run `concord razorpay seed` first")
    first = min(_ist_day(c) for c in created)
    if (today - first).days > MAX_DAYS:
        raise SmokeError(f"the orders are more than {MAX_DAYS} days old; seed a new run")
    rows: list[Json] = []
    seen: set[str] = set()
    day = first
    while day <= today:
        for item in client.recon_combined(day):
            key = json.dumps(item, sort_keys=True)
            if key not in seen:
                seen.add(key)
                rows.append(item)
        day += timedelta(days=1)
    expected = expected_entities(manifest)
    ours = [r for r in rows if r.get("entity_id") in expected]
    settlement_ids = {str(r.get("settlement_id")) for r in ours if r.get("settlement_id")}
    kept = [r for r in rows if str(r.get("settlement_id")) in settlement_ids]
    processed = {str(r.get("entity_id")) for r in ours if r.get("settlement_utr")}
    missing = {e: receipt for e, receipt in expected.items() if e not in processed}
    return PullResult(kept=kept, fetched=len(rows), missing=missing)


def pull(
    client: ReconClient,
    manifest: Manifest,
    directory: Path,
    today: Callable[[], date],
    wait_s: float = 1800.0,
    poll_s: float = 60.0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    log: Callable[[str], None] = print,
) -> PullResult:
    """Poll the recon endpoint until every expected row is in a processed settlement (or
    `wait_s` runs out), then write `recon.json` and try the settlement fetch endpoint."""
    if not (math.isfinite(wait_s) and wait_s >= 0):
        raise ValueError("wait_s must be a finite number of seconds, 0 or more")
    if not (math.isfinite(poll_s) and poll_s > 0):
        raise ValueError("poll_s must be a finite number of seconds, more than 0")
    if not expected_entities(manifest):
        raise SmokeError("no captured payments yet; pay on the checkout page, then run capture")
    deadline = clock() + wait_s
    while True:
        result = _pull_once(client, manifest, today())
        if not result.missing:
            break
        remaining = deadline - clock()
        if remaining <= 0:
            log(f"{len(result.missing)} rows not in a processed settlement yet; run pull again")
            break
        log(f"waiting for {len(result.missing)} rows to settle ({result.fetched} rows so far)")
        sleep(min(poll_s, remaining))
    envelope: Json = {"entity": "collection", "count": len(result.kept), "items": [*result.kept]}
    write_json(directory / RECON, envelope)
    for settlement_id in sorted({str(r.get("settlement_id")) for r in result.kept}):
        try:
            manifest.settlement_api[settlement_id] = client.settlement(settlement_id)
        except RazorpayError as exc:
            manifest.settlement_api[settlement_id] = {"error": str(exc)}
    save_manifest(directory, manifest)
    return result


def write_json(path: Path, value: JsonValue) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8", newline="\n")


def simulated_note(directory: Path) -> dict[str, JsonValue] | None:
    """The marker `simulate` wrote, if `directory` holds a simulated settlement."""
    path = directory / MARKER
    if not path.is_file():
        return None
    value = cast(JsonValue, json.loads(path.read_text(encoding="utf-8")))
    if not isinstance(value, dict) or value.get("simulated") is not True:
        raise SmokeError(f"{MARKER} in {directory} isn't a simulation marker")
    return value


# -- build ---------------------------------------------------------------------------------------


def ledger_entries(manifest: Manifest) -> list[LedgerEntry]:
    """The merchant's books: each created order, with what was paid and refunded."""
    entries: list[LedgerEntry] = []
    for order in manifest.orders:
        if order.order_id is None or order.created_at is None:
            continue
        refunded = sum(r.amount for r in order.live_refunds)
        meta = {"rzp_order_id": order.order_id}
        if not order.captured:
            due, status = order.amount, LedgerStatus.OPEN
        elif refunded >= order.amount:
            due, status = 0, LedgerStatus.CANCELLED
            meta["refunded"] = format_rupees(refunded)
        elif refunded:
            due, status = order.amount - refunded, LedgerStatus.PAID
            meta["refunded"] = format_rupees(refunded)
        else:
            due, status = order.amount, LedgerStatus.PAID
        entries.append(
            LedgerEntry(
                id=order.ledger_id,
                receipt=order.receipt,
                customer_ref="CUST-TEST",
                amount_due=due,
                created_at=from_unix(order.created_at),
                status=status,
                meta=meta,
            )
        )
    return entries


def _txn_ref(txn: RazorpayTxn) -> RecordRef:
    return RecordRef(kind=RecordKind.RAZORPAY_TXN, id=txn.entity_id)


def build_truth(
    manifest: Manifest,
    txns: list[RazorpayTxn],
    settlements: list[Settlement],
    bank_config: SynthConfig,
) -> tuple[Truth, str]:
    """Ground truth for the run, and the bank statement's CSV text."""
    by_id = {t.entity_id: t for t in txns}
    used: set[str] = set()
    matches: list[tuple[Loop, tuple[RecordRef, ...]]] = []
    exceptions: list[tuple[Loop, ExceptionCategory, tuple[RecordRef, ...], int, str]] = []

    for order in manifest.orders:
        if order.order_id is None:
            continue
        ledger_ref = RecordRef(kind=RecordKind.LEDGER, id=order.ledger_id)
        members = [by_id[p.id] for p in order.captured if p.id in by_id]
        members += [by_id[r.id] for r in order.live_refunds if r.id in by_id]
        used.update(t.entity_id for t in members)
        if not members:
            exceptions.append((
                Loop.A, ExceptionCategory.ORPHAN_LEDGER, (ledger_ref,), order.amount,
                "order left unpaid" if order.plan is Plan.LEAVE_UNPAID else "no payment settled",
            ))  # fmt: skip
            continue
        matches.append((Loop.A, (ledger_ref, *(_txn_ref(t) for t in members))))

    # Rows from other activity on the account that share a settlement with this run's rows.
    others = [t for t in txns if t.entity_id not in used]
    refunds_of: dict[str, list[RazorpayTxn]] = defaultdict(list)
    for t in others:
        if t.type is TxnType.REFUND and t.payment_id:
            refunds_of[t.payment_id].append(t)
    grouped: set[str] = set()
    for t in others:
        if t.type is TxnType.PAYMENT:
            group = [t, *refunds_of.get(t.entity_id, [])]
            grouped.update(x.entity_id for x in group)
            # What the merchant would be owed for it: the payment less what was refunded.
            at_risk = max(0, t.amount - sum(x.amount for x in group[1:]))
            exceptions.append((
                Loop.A, ExceptionCategory.ORPHAN_PAYMENT, tuple(_txn_ref(x) for x in group),
                at_risk, "payment from outside this run, with no ledger entry",
            ))  # fmt: skip
    for t in others:
        if t.entity_id in grouped:
            continue
        if t.type is TxnType.REFUND:
            category = ExceptionCategory.ORPHAN_PAYMENT
        elif t.dispute_id:
            category = ExceptionCategory.DISPUTE_HOLD
        else:
            category = ExceptionCategory.ADJUSTMENT
        exceptions.append(
            (Loop.A, category, (_txn_ref(t),), abs(t.net), f"{t.type.value} from outside this run")
        )

    for s in settlements:
        ref = RecordRef(kind=RecordKind.SETTLEMENT, id=s.id)
        if s.utr is None:
            exceptions.append((Loop.B, ExceptionCategory.UNSETTLED, (ref,), abs(s.amount),
                               "settlement not processed yet; no UTR, no payout"))  # fmt: skip
        elif s.amount <= 0:
            exceptions.append((Loop.B, ExceptionCategory.UNSETTLED, (ref,), abs(s.amount),
                               "settlement nets to zero or less; no payout"))  # fmt: skip

    bank = bank_for_settlements(settlements, bank_config, manifest.seed)
    matches += [(Loop.B, members) for members in bank.matches]
    exceptions += list(bank.exceptions)
    counters: dict[Loop, int] = defaultdict(int)
    truth_matches: list[TruthMatch] = []
    for loop, members in matches:
        counters[loop] += 1
        truth_matches.append(
            TruthMatch(id=f"{loop.value}-{counters[loop]:06d}", loop=loop, members=members)
        )
    truth = Truth(
        meta=TruthMeta(
            preset=SMOKE_PRESET,
            seed=manifest.seed,
            n_orders=len(manifest.orders),
            generator_version=GENERATOR_VERSION,
            config_hash=bank_config.config_hash(),
            as_of=None,
        ),
        matches=tuple(truth_matches),
        exceptions=tuple(
            TruthException(
                id=f"X-{n + 1:06d}",
                loop=loop,
                category=category,
                records=records,
                amount_at_risk=at_risk,
                note=note,
            )
            for n, (loop, category, records, at_risk, note) in enumerate(exceptions)
        ),
        duplicates=bank.duplicates,
    )
    return truth, format_bank_csv(bank.lines)


@dataclass(frozen=True)
class FeeCheck:
    entity_id: str
    type: TxnType
    amount: int
    fee: int
    tax: int
    net_ok: bool
    """Payments: `credit == amount - fee` and no debit. Refunds: `debit == amount`, no credit."""
    rates_bps: tuple[int, ...]
    """Fee rates at which ADR-004's formula gives exactly this fee and tax (payments)."""


def fee_checks(txns: list[RazorpayTxn]) -> list[FeeCheck]:
    checks: list[FeeCheck] = []
    for t in sorted(txns, key=lambda t: t.entity_id):
        if t.type is TxnType.PAYMENT:
            net_ok = t.credit == t.amount - t.fee and t.debit == 0
            rates = tuple(
                bps for bps in range(0, 1001)
                if fee_and_tax(t.amount, bps, GST_PERCENT) == (t.fee, t.tax)
            )  # fmt: skip
        elif t.type is TxnType.REFUND:
            net_ok = t.debit == t.amount and t.credit == 0
            rates = ()
        else:
            continue
        checks.append(FeeCheck(t.entity_id, t.type, t.amount, t.fee, t.tax, net_ok, rates))
    return checks


@dataclass(frozen=True)
class SmokeRun:
    manifest: Manifest
    txns: list[RazorpayTxn]
    settlements: list[Settlement]
    truth: Truth
    result: MatchResult
    metrics: RunMetrics
    fees: list[FeeCheck]
    bank_preset: str
    simulated: dict[str, JsonValue] | None = None
    """The simulation marker, when the settlement is made up (`concord razorpay simulate`)."""

    @property
    def reconciled_settlements(self) -> list[str]:
        """Settlements the matcher paired with their bank credit, exactly as ground truth has."""
        true_b = {frozenset(m.members) for m in self.truth.matches if m.loop is Loop.B}
        done: list[str] = []
        for p in self.result.accepted:
            if p.loop is Loop.B and frozenset(p.members) in true_b:
                done += [r.id for r in p.members if r.kind is RecordKind.SETTLEMENT]
        return sorted(done)

    @property
    def passed(self) -> bool:
        wrong = sum(m.wrong for m in self.metrics.loops)
        return wrong == 0 and bool(self.reconciled_settlements)


def build(directory: Path, bank_preset: str = "realistic") -> SmokeRun:
    manifest = load_manifest(directory)
    recon_text = (directory / RECON).read_text(encoding="utf-8")
    recon = parse_recon_json(recon_text)
    if recon.issues:
        raise SmokeError("recon rows Concord can't read: " + "; ".join(recon.issues))
    txns = list(recon.records)
    processed = {t.entity_id for t in txns if t.settlement_utr}
    missing = sorted(e for e in expected_entities(manifest) if e not in processed)
    if missing:
        raise SmokeError(
            f"{len(missing)} of this run's rows aren't in a processed settlement in {RECON}; "
            "run pull again"
        )
    settlements = list(derive_settlements(txns).records)
    bank_config = preset_config(bank_preset, max(1, len(manifest.orders)))
    truth, bank_csv = build_truth(manifest, txns, settlements, bank_config)
    ledger_csv = format_ledger_csv(ledger_entries(manifest))
    (directory / "ledger.csv").write_text(ledger_csv, encoding="utf-8", newline="")
    (directory / "bank.csv").write_text(bank_csv, encoding="utf-8", newline="")
    (directory / "truth.json").write_text(
        truth.model_dump_json(indent=2) + "\n", encoding="utf-8", newline=""
    )
    write_json(
        directory / "config.json",
        {"seed": manifest.seed, "config": bank_config.model_dump(mode="json")},
    )
    inputs = inputs_from_texts(ledger_csv, recon_text, bank_csv)
    result = run_matcher(inputs, MatchConfig())
    check_coverage(inputs, result, truth)
    run = SmokeRun(
        manifest=manifest,
        txns=txns,
        settlements=settlements,
        truth=truth,
        result=result,
        metrics=evaluate(inputs, result, truth),
        fees=fee_checks(txns),
        bank_preset=bank_preset,
        simulated=simulated_note(directory),
    )
    (directory / REPORT).write_text(render(run), encoding="utf-8", newline="\n")
    return run


# -- report --------------------------------------------------------------------------------------


def _masked(key_id: str) -> str:
    return key_id[:9] + "…" + key_id[-4:] if len(key_id) > 13 else key_id


def _when(moment: datetime | None) -> str:
    return "" if moment is None else moment.astimezone(IST).strftime("%Y-%m-%d %H:%M IST")


def _settlement_api(manifest: Manifest, s: Settlement) -> str:
    reply = manifest.settlement_api.get(s.id)
    if not isinstance(reply, dict):
        return "not fetched"
    if "error" in reply:
        return "unavailable (" + str(reply["error"])[:80] + ")"
    amount = reply.get("amount")
    if type(amount) is int:
        verdict = "equals" if amount == s.amount else "differs from"
        return f"{rupees(amount)}, {verdict} Σ credit - Σ debit"
    return "fetched, no amount"


def _simulated_banner(note: dict[str, JsonValue]) -> str:
    schedule = note.get("schedule", "assumed")
    return (
        "> **SIMULATED settlement.** Razorpay hadn't settled this run when the report was "
        "built, so the settlement below is made up: its id, UTR and settlement time "
        f"({schedule}). Everything else comes from Razorpay test mode, read-only: "
        "the orders, each payment's amount, fee, GST and method, and each refund. The bank "
        "statement is synthesised, as in every run. Each row's credit and debit are computed "
        "from its amount and fee, so the net checks under Domain checks hold by construction "
        "here; the fee and GST check uses Razorpay's own figures. This report is replaced by the "
        "real one once the settlement lands (`concord razorpay pull`, then `build`).\n"
    )


def render(run: SmokeRun) -> str:
    m = run.manifest
    out: list[str] = []
    verdict = "PASS" if run.passed else "FAIL"
    if run.simulated is None:
        out.append(f"# Razorpay test-mode smoke run `{m.run_tag}`: {verdict}\n")
    else:
        out.append(
            f"# Razorpay test-mode smoke run `{m.run_tag}`: {verdict} (SIMULATED settlement)\n"
        )
        out.append(_simulated_banner(run.simulated))
    out.append(
        f"Key `{_masked(m.key_id)}` (test mode), {len(m.orders)} orders planned, seed {m.seed}. "
        f"Bank statement synthesised from the settlements with the `{run.bank_preset}` bank "
        "noise, since the test-mode payout is stubbed.\n"
    )
    kind = "real" if run.simulated is None else "(simulated)"
    out.append(
        f"Passes when at least one {kind} settlement is matched to its bank credit exactly as "
        f"ground truth has it, with no wrong match. Settlements reconciled: "
        f"{', '.join(f'`{s}`' for s in run.reconciled_settlements) or 'none'}.\n"
    )

    out.append("## Orders\n")
    out.append("| Receipt | Order | Amount | Plan | Payments | Refunds |")
    out.append("|---|---|---|---|---|---|")
    for o in m.orders:
        pays = ", ".join(f"`{p.id}` {p.status}" for p in o.payments) or "none"
        refunds = ", ".join(f"`{r.id}` {rupees(r.amount)}" for r in o.refunds) or "none"
        out.append(
            f"| {o.receipt} | `{o.order_id or '-'}` | {rupees(o.amount)} | {o.plan.value} "
            f"| {pays} | {refunds} |"
        )

    out.append("\n## Settlements\n")
    out.append(
        "| Settlement | UTR | Rows | Σ credit - Σ debit | Fees (GST) | Settled | Fetch API |"
    )
    out.append("|---|---|---|---|---|---|---|")
    for s in run.settlements:
        out.append(
            f"| `{s.id}` | `{s.utr or '-'}` | {len(s.txn_ids)} | {rupees(s.amount)} "
            f"| {rupees(s.fees)} ({rupees(s.tax)}) | {_when(s.created_at)} "
            f"| {'simulated; nothing to fetch' if run.simulated else _settlement_api(m, s)} |"
        )

    out.append("\n## Domain checks\n")
    pays = [f for f in run.fees if f.type is TxnType.PAYMENT]
    refunds = [f for f in run.fees if f.type is TxnType.REFUND]
    nets = sum(f.net_ok for f in pays)
    out.append(f"- Payments with `credit = amount - fee` and no debit: {nets} of {len(pays)}.")
    fits = [f for f in pays if f.rates_bps]
    out.append(
        f"- Payments whose fee and tax fit ADR-004's formula (base fee rounded half up, "
        f"then {GST_PERCENT}% GST on it) at some whole-bps rate: {len(fits)} of {len(pays)}."
    )
    for f in pays:
        if not f.rates_bps:
            rate = "doesn't fit the formula"
        elif len(f.rates_bps) == 1:
            rate = f"fits at {f.rates_bps[0]} bps"
        else:
            rate = f"fits at {f.rates_bps[0]}–{f.rates_bps[-1]} bps"
        out.append(
            f"  - `{f.entity_id}`: amount {rupees(f.amount)}, fee {rupees(f.fee)}, "
            f"tax {rupees(f.tax)}; {rate}."
        )
    rnets = sum(f.net_ok for f in refunds)
    out.append(f"- Refunds with `debit = amount` and no credit: {rnets} of {len(refunds)}.")
    utrs = [s.utr for s in run.settlements if s.utr]
    out.append(f"- Settlements with a UTR: {len(utrs)} of {len(run.settlements)}.")

    metrics = run.metrics
    out.append("\n## Pipeline\n")
    out.append(f"Run `{run.result.run_id}`.\n")
    out.append("| Loop | Records | True matches | Accepted | Correct | Exceptions | Match rate |")
    out.append("|---|---|---|---|---|---|---|")
    for loop in metrics.loops:
        out.append(
            f"| {loop.loop.value} | {loop.records} | {loop.true_matches} | {loop.accepted} "
            f"| {loop.correct} | {loop.exceptions} | {format_bps(loop.match_rate_bps)} |"
        )
    out.append(
        f"\nPrecision {format_bps(metrics.precision_bps)}, match rate "
        f"{format_bps(metrics.match_rate_bps)} (ceiling {format_bps(metrics.ceiling_bps)}).\n"
    )
    if metrics.wrong_matches:
        out.append("Wrong matches:\n")
        for w in metrics.wrong_matches:
            out.append(f"- `{w.id}` ({w.rule}): {', '.join(w.truth)}")
    out.append("\n### Exceptions\n")
    if not run.result.exceptions:
        out.append("None.")
    else:
        out.append("| Loop | Category | At risk | Diagnosis |")
        out.append("|---|---|---|---|")
        for e in run.result.exceptions:
            diagnosis = e.diagnosis.replace("|", "\\|").replace("\n", " ")
            out.append(
                f"| {e.loop.value} | {e.category.value} | {rupees(e.amount_at_risk)} "
                f"| {diagnosis} |"
            )
    return "\n".join(out) + "\n"
