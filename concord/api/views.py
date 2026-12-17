"""What the dashboard shows, built from a stored run: pure functions over the results store.

Every amount is paise as `int` and every rate is basis points as `int`, so nothing on the way to
the screen is a float. A run's result and inputs never change once recorded, so a loaded run is
cached; review decisions are appended to the audit log, so they are read fresh every time.
"""

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, JsonValue

from concord.audit import INPUT_FILES
from concord.eval.metrics import CoverageError, evaluate
from concord.eval.score import bps
from concord.match import ReconInputs, inputs_from_texts
from concord.match.gate import journal_effect, signed_gross
from concord.match.pipeline import MatchResult
from concord.models import (
    AuditEvent,
    BankCredit,
    LedgerEntry,
    Loop,
    MatchProposal,
    RazorpayTxn,
    ReconException,
    RecordKind,
    RecordRef,
    Settlement,
    Stage,
)
from concord.store import SqliteStore
from concord.synth.truth import Truth


class _View(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# -- runs -----------------------------------------------------------------------------------------


class RunSummary(_View):
    run_id: str
    label: str
    recorded_at: datetime | None
    records: int
    accepted: int
    exceptions: int
    reviewed: int


class FunnelStep(_View):
    loop: Loop
    stage: Stage
    matches: int
    records: int


class LoopOverview(_View):
    loop: Loop
    records: int
    records_matched: int
    match_rate_bps: int
    value_reconciled: int
    """Paise reconciled automatically: ledger amounts (Loop A) or bank credits (Loop B)."""
    value_at_risk: int
    exceptions: int


class Accuracy(_View):
    """Scored against the dataset's ground truth (synthetic runs only)."""

    precision_bps: int
    recall_bps: int
    ceiling_bps: int
    """The best match rate any matcher could reach: records that belong to a true match."""
    wrong_matches: int
    exceptions_per_1000: int


class AgentOverview(_View):
    provider: str
    model: str
    clusters: int
    asked_model: int
    auto_resolved: int
    gate_rejects: int
    model_errors: int
    """Model calls that got no usable reply (server down, timeout); their cases went to review."""


class RunOverview(_View):
    run_id: str
    label: str
    recorded_at: datetime | None
    matcher_version: str
    code_version: str
    record_counts: dict[str, int]
    records: int
    records_matched: int
    match_rate_bps: int
    value_reconciled: int
    value_at_risk: int
    accepted: int
    exceptions: int
    reviewed: int
    gate_rejects: int
    ingest_issues: tuple[str, ...]
    loops: tuple[LoopOverview, LoopOverview]
    funnel: tuple[FunnelStep, ...]
    elapsed_ms: int | None
    records_per_second: int | None
    accuracy: Accuracy | None
    accuracy_note: str
    agent: AgentOverview | None


# -- records and matches -------------------------------------------------------------------------


class RecordView(_View):
    kind: RecordKind
    id: str
    amount: int
    """The record's headline amount in paise: amount due, gross amount, settlement net or credit.
    For a recon row it is negative when money left (a refund or other debit)."""
    when: str
    label: str
    details: dict[str, JsonValue]
    match_id: str | None = None
    exception_ids: tuple[str, ...] = ()


class ArithmeticLine(_View):
    label: str
    amount: int


class Arithmetic(_View):
    lines: tuple[ArithmeticLine, ...]
    difference: int
    """First line minus the second: what the match leaves unexplained before journal entries."""
    journal_total: int
    """The journal entries' signed effect on the loop's control account (`journal_effect`)."""
    unexplained: int
    """`difference - journal_total`: zero when the entries account for the difference."""
    """`difference` minus the proposed journal entries; the gate requires it to be 0."""


class MatchView(_View):
    id: str
    loop: Loop
    stage: Stage
    rule: str
    confidence_bps: int
    delta: int
    evidence: dict[str, JsonValue]
    journal_entries: tuple[dict[str, JsonValue], ...]
    members: tuple[RecordView, ...]
    arithmetic: Arithmetic


class ReviewView(_View):
    decision: str
    reviewer: str
    note: str
    at: datetime
    seq: int


class ExceptionView(_View):
    id: str
    loop: Loop
    category: str
    status: str
    amount_at_risk: int
    diagnosis: str
    records: tuple[RecordView, ...]
    proposal: MatchView | None
    agent_trace_id: str | None
    review: ReviewView | None


class RecordDetail(_View):
    record: RecordView
    match: MatchView | None
    exceptions: tuple[ExceptionView, ...]


# -- audit ----------------------------------------------------------------------------------------


class EventView(_View):
    seq: int
    ts: datetime
    actor: str
    action: str
    summary: str
    hash: str
    prev_hash: str
    payload: dict[str, JsonValue]


class AuditPage(_View):
    run_id: str
    total: int
    offset: int
    events: tuple[EventView, ...]


# -- loading --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class LoadedRun:
    """A recorded run with its inputs, and the lookups the screens need."""

    run_id: str
    label: str
    result: MatchResult
    inputs: ReconInputs
    truth: Truth | None
    match_of: dict[RecordRef, MatchProposal] = field(default_factory=dict[RecordRef, MatchProposal])
    exceptions_of: dict[RecordRef, tuple[str, ...]] = field(
        default_factory=dict[RecordRef, tuple[str, ...]]
    )


class NotFoundError(LookupError):
    pass


def open_store(db: Path, *, write: bool = False) -> SqliteStore:
    """The store at `db`, which must already exist: the dashboard never creates one. Reads
    open it read-only, so viewing a store never upgrades or changes it; only a review, which
    appends an audit event, opens it for writing."""
    if not db.is_file():
        hint = "record a run with `concord match --db` first"
        raise NotFoundError(f"no results store at {db.as_posix()}; {hint}")
    try:
        return SqliteStore(db, read_only=not write)
    except (ValueError, sqlite3.DatabaseError) as exc:
        raise NotFoundError(str(exc)) from None


def load_run(db: Path, run_id: str) -> LoadedRun:
    store = open_store(db)
    try:
        fingerprint = store.run_fingerprint(run_id)
    except KeyError:
        raise NotFoundError(f"no run {run_id}") from None
    return _load_run(str(db.resolve()), run_id, fingerprint)


@lru_cache(maxsize=8)
def _load_run(db: str, run_id: str, _fingerprint: str) -> LoadedRun:
    # `_fingerprint` covers everything read below, so a store replaced or edited on disk
    # loads afresh while an unchanged run is built once.
    store = open_store(Path(db))
    labels = dict(store.list_runs())
    if run_id not in labels:
        raise NotFoundError(f"no run {run_id}")
    result = store.load_run(run_id)
    started = next((e for e in store.events(run_id) if e.action == "run_started"), None)
    if started is None:
        raise NotFoundError(f"run {run_id} has no audit log, so its inputs aren't stored")
    hashes = started.payload.get("inputs")
    if not isinstance(hashes, dict):
        raise NotFoundError(f"run {run_id} doesn't name its inputs")
    texts: list[str] = []
    for name in INPUT_FILES:
        digest = hashes.get(name)
        if not isinstance(digest, str):
            raise NotFoundError(f"run {run_id} doesn't name its {name}")
        texts.append(store.get_blob(digest).decode("utf-8"))
    inputs = inputs_from_texts(*texts)
    extras = store.extras(run_id)
    truth = None
    if extras is not None and extras.truth_sha256 is not None:
        truth = Truth.model_validate_json(store.get_blob(extras.truth_sha256))
    match_of = {ref: p for p in result.accepted for ref in p.members}
    exceptions_of: dict[RecordRef, list[str]] = {}
    for x in result.exceptions:
        for ref in x.records:
            exceptions_of.setdefault(ref, []).append(x.id)
    return LoadedRun(
        run_id=run_id,
        label=labels[run_id],
        result=result,
        inputs=inputs,
        truth=truth,
        match_of=match_of,
        exceptions_of={ref: tuple(ids) for ref, ids in exceptions_of.items()},
    )


# -- building -------------------------------------------------------------------------------------


def list_runs(db: Path) -> list[RunSummary]:
    store = open_store(db)
    out: list[RunSummary] = []
    for run_id, label in store.list_runs():
        result = store.load_run(run_id)
        extras = store.extras(run_id)
        out.append(
            RunSummary(
                run_id=run_id,
                label=label,
                recorded_at=None if extras is None else extras.recorded_at,
                records=sum(result.record_counts.values()),
                accepted=len(result.accepted),
                exceptions=len(result.exceptions),
                reviewed=len(latest_reviews(store.events(run_id))),
            )
        )
    # Newest first; runs recorded before extras existed have no time and go last.
    out.sort(key=lambda r: "" if r.recorded_at is None else r.recorded_at.isoformat(), reverse=True)
    return out


def record_view(run: LoadedRun, ref: RecordRef) -> RecordView:
    inputs = run.inputs
    details: dict[str, JsonValue]
    if ref.kind is RecordKind.LEDGER:
        e: LedgerEntry = inputs.ledger_by_id[ref.id]
        amount, when, label = e.amount_due, e.created_at.isoformat(), e.receipt
        details = {
            "receipt": e.receipt,
            "customer_ref": e.customer_ref,
            "status": e.status.value,
            "amount_due": e.amount_due,
            **{f"meta.{k}": v for k, v in sorted(e.meta.items())},
        }
    elif ref.kind is RecordKind.RAZORPAY_TXN:
        t: RazorpayTxn = inputs.txn_by_id[ref.id]
        amount, when, label = signed_gross(t), t.created_at.isoformat(), t.type.value
        details = {
            "type": t.type.value,
            "amount": t.amount,
            "credit": t.credit,
            "debit": t.debit,
            "fee": t.fee,
            "tax": t.tax,
            "settlement_id": t.settlement_id,
            "settlement_utr": t.settlement_utr,
            "order_id": t.order_id,
            "order_receipt": t.order_receipt,
            "payment_id": t.payment_id,
            "dispute_id": t.dispute_id,
            "method": t.method,
            "on_hold": t.on_hold,
            "settled_at": None if t.settled_at is None else t.settled_at.isoformat(),
        }
    elif ref.kind is RecordKind.SETTLEMENT:
        s: Settlement = inputs.settlement_by_id[ref.id]
        amount, when, label = s.amount, s.created_at.isoformat(), s.utr or "no UTR"
        details = {
            "amount": s.amount,
            "fees": s.fees,
            "tax": s.tax,
            "utr": s.utr,
            "rows": len(s.txn_ids),
        }
    else:
        b: BankCredit = inputs.bank_by_id[ref.id]
        amount, when, label = b.amount, b.value_date.isoformat(), b.narration
        details = {
            "amount": b.amount,
            "value_date": b.value_date.isoformat(),
            "narration": b.narration,
            "utr_extracted": b.utr_extracted,
        }
    match = run.match_of.get(ref)
    return RecordView(
        kind=ref.kind,
        id=ref.id,
        amount=amount,
        when=when,
        label=label,
        details=details,
        match_id=None if match is None else match.id,
        exception_ids=run.exceptions_of.get(ref, ()),
    )


def _known(run: LoadedRun, ref: RecordRef) -> bool:
    return run.inputs.exists(ref)


def arithmetic(run: LoadedRun, proposal: MatchProposal) -> Arithmetic:
    inputs = run.inputs
    members = [m for m in proposal.members if _known(run, m)]
    if proposal.loop is Loop.A:
        left = sum(
            inputs.ledger_by_id[m.id].amount_due for m in members if m.kind is RecordKind.LEDGER
        )
        txns = [inputs.txn_by_id[m.id] for m in members if m.kind is RecordKind.RAZORPAY_TXN]
        right = sum(signed_gross(t) for t in txns)
        lines = (
            ArithmeticLine(label="Ledger amount due", amount=left),
            ArithmeticLine(label="Razorpay gross (payments less refunds)", amount=right),
            ArithmeticLine(label="Razorpay fees (GST included)", amount=sum(t.fee for t in txns)),
            ArithmeticLine(label="Net to settle", amount=sum(t.credit - t.debit for t in txns)),
        )
    else:
        left = sum(
            inputs.settlement_by_id[m.id].amount for m in members if m.kind is RecordKind.SETTLEMENT
        )
        right = sum(
            inputs.bank_by_id[m.id].amount for m in members if m.kind is RecordKind.BANK_CREDIT
        )
        lines = (
            ArithmeticLine(label="Settlements (net)", amount=left),
            ArithmeticLine(label="Bank credits", amount=right),
        )
    # The same signed effect the gate checks: crediting the control account covers a
    # shortfall, debiting it covers an excess, and an entry that doesn't move it covers nothing.
    effect, _ = journal_effect(proposal)
    difference = left - right
    return Arithmetic(
        lines=lines,
        difference=difference,
        journal_total=effect,
        unexplained=difference - effect,
    )


def match_view(run: LoadedRun, proposal: MatchProposal) -> MatchView:
    return MatchView(
        id=proposal.id,
        loop=proposal.loop,
        stage=proposal.stage,
        rule=proposal.rule,
        confidence_bps=proposal.confidence_bps,
        delta=proposal.delta,
        evidence=dict(proposal.evidence),
        journal_entries=tuple(j.model_dump(mode="json") for j in proposal.journal_entries),
        members=tuple(record_view(run, m) for m in proposal.members if _known(run, m)),
        arithmetic=arithmetic(run, proposal),
    )


def latest_reviews(events: Iterable[AuditEvent]) -> dict[str, ReviewView]:
    """Each exception's latest review decision, by exception id."""
    out: dict[str, ReviewView] = {}
    for e in events:
        if e.action != "review_decision":
            continue
        xid, decision, reviewer = (
            e.payload.get(k) for k in ("exception_id", "decision", "reviewer")
        )
        note = e.payload.get("note", "")
        if isinstance(xid, str) and isinstance(decision, str) and isinstance(reviewer, str):
            out[xid] = ReviewView(
                decision=decision,
                reviewer=reviewer,
                note=note if isinstance(note, str) else "",
                at=e.ts,
                seq=e.seq,
            )
    return out


def exception_view(
    run: LoadedRun, x: ReconException, reviews: dict[str, ReviewView]
) -> ExceptionView:
    return ExceptionView(
        id=x.id,
        loop=x.loop,
        category=x.category.value,
        status=x.status.value,
        amount_at_risk=x.amount_at_risk,
        diagnosis=x.diagnosis,
        records=tuple(record_view(run, r) for r in x.records if _known(run, r)),
        proposal=None if x.proposed_resolution is None else match_view(run, x.proposed_resolution),
        agent_trace_id=x.agent_trace_id,
        review=reviews.get(x.id),
    )


def exception_queue(run: LoadedRun, events: Iterable[AuditEvent]) -> list[ExceptionView]:
    """The run's exceptions, most money at risk first."""
    reviews = latest_reviews(events)
    ordered = sorted(run.result.exceptions, key=lambda x: (-x.amount_at_risk, x.id))
    return [exception_view(run, x, reviews) for x in ordered]


def _loop_overview(run: LoadedRun, loop: Loop) -> LoopOverview:
    kinds = (
        (RecordKind.LEDGER, RecordKind.RAZORPAY_TXN)
        if loop is Loop.A
        else (RecordKind.SETTLEMENT, RecordKind.BANK_CREDIT)
    )
    records = len(_refs(run.inputs, kinds))
    accepted = [p for p in run.result.accepted if p.loop is loop]
    matched = {m for p in accepted for m in p.members if m.kind in kinds}
    value = 0
    for p in accepted:
        for m in p.members:
            if m.kind is RecordKind.LEDGER and m.id in run.inputs.ledger_by_id:
                value += run.inputs.ledger_by_id[m.id].amount_due
            elif m.kind is RecordKind.BANK_CREDIT and m.id in run.inputs.bank_by_id:
                value += run.inputs.bank_by_id[m.id].amount
    exceptions = [x for x in run.result.exceptions if x.loop is loop]
    return LoopOverview(
        loop=loop,
        records=records,
        records_matched=len(matched),
        match_rate_bps=bps(len(matched), records),
        value_reconciled=value,
        value_at_risk=sum(x.amount_at_risk for x in exceptions),
        exceptions=len(exceptions),
    )


def _refs(inputs: ReconInputs, kinds: Iterable[RecordKind]) -> list[RecordRef]:
    wanted = set(kinds)
    return [r for r in inputs.all_refs() if r.kind in wanted]


def _agent(events: list[AuditEvent], result: MatchResult) -> AgentOverview | None:
    started = next((e for e in events if e.action == "run_started"), None)
    setup = None if started is None else started.payload.get("agent")
    if not isinstance(setup, dict):
        return None
    decisions = [e for e in events if e.action == "agent_decision"]
    provider, model = setup.get("provider"), setup.get("model")
    return AgentOverview(
        provider=provider if isinstance(provider, str) else "",
        model=model if isinstance(model, str) else "",
        clusters=len(decisions),
        asked_model=sum(1 for e in decisions if e.payload.get("asked_model") is True),
        auto_resolved=sum(1 for p in result.accepted if p.stage is Stage.AGENT),
        gate_rejects=sum(
            1 for e in events if e.action == "gate_rejected" and e.actor.value == "agent"
        ),
        model_errors=sum(
            1 for e in events if e.action == "llm_exchange" and e.payload.get("error") is not None
        ),
    )


def overview(run: LoadedRun, store: SqliteStore) -> RunOverview:
    result = run.result
    events = store.events(run.run_id)
    extras = store.extras(run.run_id)
    loops = (_loop_overview(run, Loop.A), _loop_overview(run, Loop.B))
    records = sum(lo.records for lo in loops)
    matched = sum(lo.records_matched for lo in loops)
    elapsed = None if extras is None else extras.elapsed_ms
    accuracy: Accuracy | None = None
    note = "No ground truth was recorded with this run, so precision can't be measured."
    if run.truth is not None:
        try:
            metrics = evaluate(run.inputs, result, run.truth)
        except CoverageError as exc:
            note = f"The recorded ground truth doesn't cover this run's records: {exc}"
        else:
            accuracy = Accuracy(
                precision_bps=metrics.precision_bps,
                recall_bps=metrics.recall_bps,
                ceiling_bps=metrics.ceiling_bps,
                wrong_matches=len(metrics.wrong_matches),
                exceptions_per_1000=metrics.exceptions_per_1000,
            )
            note = "Scored against the dataset's ground truth."
    return RunOverview(
        run_id=run.run_id,
        label=run.label,
        recorded_at=None if extras is None else extras.recorded_at,
        matcher_version=result.matcher_version,
        code_version=result.code_version,
        record_counts=dict(result.record_counts),
        records=records,
        records_matched=matched,
        match_rate_bps=bps(matched, records),
        value_reconciled=sum(lo.value_reconciled for lo in loops),
        value_at_risk=sum(x.amount_at_risk for x in result.exceptions),
        accepted=len(result.accepted),
        exceptions=len(result.exceptions),
        reviewed=len(latest_reviews(events)),
        gate_rejects=len(result.gate_rejects),
        ingest_issues=result.ingest_issues,
        loops=loops,
        funnel=tuple(
            FunnelStep(loop=f.loop, stage=f.stage, matches=f.matches, records=f.records)
            for f in result.funnel
        ),
        elapsed_ms=elapsed,
        records_per_second=None if not elapsed else records * 1000 // elapsed,
        accuracy=accuracy,
        accuracy_note=note,
        agent=_agent(events, result),
    )


_SEARCHED = ("utr", "receipt", "narration", "order_id", "payment_id")
"""Detail fields searched besides the id and label (a payment's own receipt among them)."""


def search_records(run: LoadedRun, query: str, limit: int) -> list[RecordView]:
    """Records whose id, receipt, UTR or narration contains `query` (case ignored). An empty
    query lists the records in exceptions first, then the rest."""
    q = query.strip().lower()
    kinds = tuple(RecordKind)
    refs = _refs(run.inputs, kinds)
    if not q:
        refs.sort(key=lambda r: (r not in run.exceptions_of, kinds.index(r.kind), r.id))
        return [record_view(run, r) for r in refs[:limit]]
    out: list[RecordView] = []
    for ref in refs:
        view = record_view(run, ref)
        haystack = [ref.id, view.label]
        haystack += [
            v
            for k, v in view.details.items()
            if isinstance(v, str) and any(word in k for word in _SEARCHED)
        ]
        if any(q in h.lower() for h in haystack):
            out.append(view)
            if len(out) >= limit:
                break
    return out


def record_detail(
    run: LoadedRun, store: SqliteStore, kind: RecordKind, record_id: str
) -> RecordDetail:
    ref = RecordRef(kind=kind, id=record_id)
    if not _known(run, ref):
        raise NotFoundError(f"run {run.run_id} has no {kind.value} {record_id}")
    reviews = latest_reviews(store.events(run.run_id))
    by_id = {x.id: x for x in run.result.exceptions}
    match = run.match_of.get(ref)
    return RecordDetail(
        record=record_view(run, ref),
        match=None if match is None else match_view(run, match),
        exceptions=tuple(
            exception_view(run, by_id[xid], reviews) for xid in run.exceptions_of.get(ref, ())
        ),
    )


def format_rupees(paise: JsonValue) -> str:
    """Paise as rupees with Indian digit grouping: 1,23,456.78."""
    if not isinstance(paise, int) or isinstance(paise, bool):
        return "?"
    sign = "-" if paise < 0 else ""
    rupees, rest = divmod(abs(paise), 100)
    digits = str(rupees)
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return f"{sign}\u20b9{','.join([*groups, tail])}.{rest:02d}"


def summarize(event: AuditEvent) -> str:
    """One line describing an audit event."""
    p = event.payload
    match event.action:
        case "run_started":
            agent = p.get("agent")
            model = agent.get("model") if isinstance(agent, dict) else None
            return f"run started: matcher {p.get('matcher_version')}" + (
                f", agent model {model}" if isinstance(model, str) and model else ""
            )
        case "match_accepted":
            members = p.get("members")
            n = len(members) if isinstance(members, list) else 0
            return f"loop {p.get('loop')} {p.get('stage')} matched {n} records ({p.get('rule')})"
        case "gate_rejected":
            reasons = p.get("reasons")
            first = reasons[0] if isinstance(reasons, list) and reasons else "no reason given"
            return f"gate blocked a proposal: {first}"
        case "llm_exchange":
            return (
                "model reply recorded"
                if p.get("error") is None
                else f"model call failed: {p.get('error')}"
            )
        case "agent_decision":
            return f"agent: {p.get('status')}, {p.get('diagnosis')}"
        case "exception_raised":
            return (
                f"exception {p.get('category')}: {format_rupees(p.get('amount_at_risk'))} at risk"
            )
        case "run_finished":
            return f"run finished: {p.get('accepted')} matches, {p.get('exceptions')} exceptions"
        case "review_decision":
            return f"{p.get('reviewer')} {p.get('decision')}ed {p.get('exception_id')}"
        case _:
            return event.action


def audit_page(store: SqliteStore, run_id: str, offset: int, limit: int) -> AuditPage:
    events = store.events(run_id)
    if not events:
        raise NotFoundError(f"run {run_id} has no audit log")
    window = events[offset : offset + limit]
    return AuditPage(
        run_id=run_id,
        total=len(events),
        offset=offset,
        events=tuple(
            EventView(
                seq=e.seq,
                ts=e.ts,
                actor=e.actor.value,
                action=e.action,
                summary=summarize(e),
                hash=e.hash,
                prev_hash=e.prev_hash,
                payload=dict(e.payload),
            )
            for e in window
        ),
    )
