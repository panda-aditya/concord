"""Loop B: Razorpay settlements <-> bank statement credits.

- S1: the credit carries a settlement's UTR exactly and the amounts are equal.
- S2: the UTR is one edit away (garbled) and the amounts are equal; or the credit carries no
  usable UTR and exactly one settlement in its date window has the same amount, and no other
  such credit wants that settlement.
- S3: batched credits. A subset of settlements in the window sums exactly to the credit. If the
  credit's UTR names one settlement (the batch's first), the subset must include it. Accepted
  only when exactly one subset fits and no other credit wants any of its settlements; otherwise
  the credit goes to review with every candidate listed.

Settlements that are unprocessed (no UTR) or net to zero or less are never paid out, so they're
never candidates.
"""

import bisect
from collections import defaultdict
from collections.abc import Iterable, Sequence, Set
from dataclasses import dataclass
from datetime import date, timedelta

from pydantic import JsonValue

from concord.ingest import utr_candidates
from concord.match.common import (
    bank_ref,
    exception_id,
    proposal_id,
    settlement_ref,
    sort_refs,
)
from concord.match.config import MatchConfig
from concord.match.gate import lag_problem
from concord.match.inputs import ReconInputs, ist_date
from concord.match.keys import alnum_upper, deletion_variants, within_one_edit
from concord.match.subset import SubsetSearch, find_subsets
from concord.models import (
    BankCredit,
    ExceptionCategory,
    ExceptionStatus,
    Loop,
    MatchProposal,
    ProposedJournalEntry,
    ReconException,
    RecordRef,
    Settlement,
    Stage,
)

_MIN_PREFIX = 12
"""A truncated UTR token must keep at least this many characters to count as a near match."""


@dataclass(frozen=True)
class _Anchor:
    exact: tuple[str, ...]
    """Settlement ids whose UTR appears on the credit exactly."""
    near: tuple[str, ...]
    """Settlement ids whose UTR is one edit away from (or truncated to) a token on the credit."""
    tokens: tuple[str, ...]

    @property
    def settlement(self) -> str | None:
        """The one settlement this credit names, if it names exactly one."""
        if len(self.exact) == 1:
            return self.exact[0]
        if not self.exact and len(self.near) == 1:
            return self.near[0]
        return None

    @property
    def fuzzy(self) -> bool:
        return not self.exact

    @property
    def named(self) -> tuple[str, ...]:
        return self.exact or self.near


@dataclass(frozen=True)
class _Search:
    """Subsets of settlements that could make up one credit."""

    anchor: str | None
    solutions: tuple[tuple[str, ...], ...]
    """Each solution is the full member set (anchor included)."""
    complete: bool
    note: str = ""
    considered: tuple[str, ...] = ()
    """Every settlement the search looked at. When the search didn't finish, any of them could
    belong to this credit, so other credits can't claim them."""

    @property
    def unique(self) -> tuple[str, ...] | None:
        if self.complete and len(self.solutions) == 1:
            return self.solutions[0]
        return None


def credit_tokens(credit: BankCredit) -> tuple[str, ...]:
    """UTR-like tokens on a bank line: the reference column first, then the narration."""
    tokens: list[str] = []
    for text in (credit.raw.get("ref_no", ""), credit.narration):
        for token in utr_candidates(text):
            if token not in tokens:
                tokens.append(token)
    if credit.utr_extracted and credit.utr_extracted not in tokens:
        tokens.insert(0, credit.utr_extracted)
    return tuple(tokens)


def looks_like_razorpay(credit: BankCredit) -> bool:
    return "RAZORPAY" in alnum_upper(credit.narration)


class LoopB:
    def __init__(self, inputs: ReconInputs, config: MatchConfig) -> None:
        self.inputs = inputs
        self.config = config
        self.payable = sorted(
            (s for s in inputs.settlements if s.utr is not None and s.amount > 0),
            key=lambda s: (ist_date(s.created_at), s.id),
        )
        self.payable_ids = {s.id for s in self.payable}
        self.dates = [ist_date(s.created_at) for s in self.payable]
        self.by_utr: dict[str, list[str]] = defaultdict(list)
        self.by_variant: dict[str, list[str]] = defaultdict(list)
        self.by_prefix: dict[str, list[str]] = defaultdict(list)
        # Every settlement with a UTR is indexed, payable or not: a credit that names one that
        # can't be paid out must stay unmatched, not fall back to amount-only matching.
        for s in sorted(inputs.settlements, key=lambda s: s.id):
            if s.utr is None:
                continue
            utr = alnum_upper(s.utr)
            self.by_utr[utr].append(s.id)
            for variant in set(deletion_variants(utr)):
                self.by_variant[variant].append(s.id)
            for end in range(_MIN_PREFIX, len(utr)):
                self.by_prefix[utr[:end]].append(s.id)
        self.anchors = {c.id: self._anchor(c) for c in inputs.bank}

    # -- keys and windows -----------------------------------------------------------------

    def _anchor(self, credit: BankCredit) -> _Anchor:
        tokens = credit_tokens(credit)
        exact: set[str] = set()
        near: set[str] = set()
        for token in tokens:
            exact.update(self.by_utr.get(token, []))
            for variant in set(deletion_variants(token)):
                for sid in self.by_variant.get(variant, []):
                    utr = alnum_upper(self.inputs.settlement_by_id[sid].utr or "")
                    if within_one_edit(token, utr):
                        near.add(sid)
            near.update(self.by_prefix.get(token, []))
        return _Anchor(tuple(sorted(exact)), tuple(sorted(near - exact)), tokens)

    def _window(self, credit: BankCredit, consumed: Set[RecordRef]) -> list[Settlement]:
        """Live payable settlements whose date allows this credit to be their payout."""
        earliest: date = credit.value_date - timedelta(days=self.config.bank_max_lag_days)
        lo = bisect.bisect_left(self.dates, earliest)
        hi = bisect.bisect_right(self.dates, credit.value_date)
        return [
            s
            for s in self.payable[lo:hi]
            if settlement_ref(s) not in consumed and lag_problem(credit, s, self.config) is None
        ]

    def _live_credits(self, consumed: Set[RecordRef]) -> list[BankCredit]:
        return [c for c in self.inputs.bank if bank_ref(c) not in consumed and c.amount > 0]

    def _named_elsewhere(self, credits: Iterable[BankCredit]) -> dict[str, list[str]]:
        """Settlement id -> credits whose UTR names it (exactly, or as their only near match)."""
        named: dict[str, list[str]] = defaultdict(list)
        for c in credits:
            anchor = self.anchors[c.id]
            for sid in anchor.named:
                named[sid].append(c.id)
        return named

    def _search(
        self,
        credit: BankCredit,
        consumed: Set[RecordRef],
        named: dict[str, list[str]],
        *,
        slack_from: int = 0,
        slack: int = 0,
        allow_single: bool = False,
    ) -> _Search:
        """Subsets of the window that sum to the credit, plus `slack_from`..`slack_from+slack`
        paise (for finding short credits). The credit's anchor, if any, must be included;
        settlements another credit names by UTR are left out."""
        cfg = self.config
        anchor_id = self.anchors[credit.id].settlement
        window = [
            s
            for s in self._window(credit, consumed)
            if s.id != anchor_id and all(c == credit.id for c in named.get(s.id, []))
        ]
        target = credit.amount + slack_from
        exact = slack_from == 0 and slack == 0
        min_size = 2 if exact and not allow_single else 1
        if anchor_id is not None:
            anchor = self.inputs.settlement_by_id[anchor_id]
            # A held-back anchor is searched like any other, so the credit still claims what
            # it could batch with; the pipeline never accepts a match containing it.
            if settlement_ref(anchor) in consumed:
                return _Search(anchor_id, (), True, f"its UTR names {anchor_id}, already matched")
            if anchor_id not in self.payable_ids:
                return _Search(anchor_id, (), True, f"its UTR names {anchor_id}, not payable")
            if lag_problem(credit, anchor, cfg) is not None:
                return _Search(anchor_id, (), True, f"its UTR names {anchor_id}, out of window")
            target -= anchor.amount
            min_size = 1
        looked_at: list[str] = [s.id for s in window]
        if anchor_id is not None:
            looked_at.append(anchor_id)
        considered = tuple(sorted(looked_at))
        # The anchor alone fits when what's left of the target is within the slack.
        alone = anchor_id is not None and target <= 0 <= target + slack
        solutions: list[tuple[str, ...]] = [(anchor_id,)] if alone and anchor_id else []
        # Extra settlements (each at least 1 paisa) fit when the top of the range is positive.
        top = target + slack
        if top <= 0:
            return _Search(anchor_id, tuple(solutions), True, considered=considered)
        low = max(target, 1)
        if len(window) > cfg.subset_max_candidates:
            note = f"{len(window)} settlements in the window; too many to search"
            return _Search(anchor_id, tuple(solutions), False, note, considered)
        found: SubsetSearch = find_subsets(
            low,
            [(s.id, s.amount) for s in window],
            min_size=min_size,
            max_size=cfg.subset_max_size - (1 if anchor_id else 0),
            max_solutions=cfg.subset_max_solutions,
            max_nodes=cfg.subset_max_nodes,
            slack=top - low,
        )
        solutions += [
            tuple(sorted((anchor_id, *sol))) if anchor_id else sol for sol in found.solutions
        ]
        return _Search(anchor_id, tuple(sorted(solutions)), found.complete, considered=considered)

    # -- proposals ------------------------------------------------------------------------

    def _plan(
        self, consumed: Set[RecordRef]
    ) -> tuple[list[BankCredit], dict[str, list[str]], dict[str, _Search], dict[str, set[str]]]:
        """Each live credit's search, and which credits want each settlement. A credit whose
        search didn't finish wants everything it looked at."""
        credits = self._live_credits(consumed)
        named = self._named_elsewhere(credits)
        searches: dict[str, _Search] = {}
        wanted: dict[str, set[str]] = defaultdict(set)
        for credit in credits:
            anchor = self.anchors[credit.id]
            sid = anchor.settlement
            if anchor.named and (sid is None or named[sid] != [credit.id]):
                continue
            search = self._search(credit, consumed, named, allow_single=True)
            searches[credit.id] = search
            claimed = search.considered if not search.complete else ()
            for member in {*claimed, *(m for sol in search.solutions for m in sol)}:
                wanted[member].add(credit.id)
        return credits, named, searches, wanted

    def _rule(self, credit: BankCredit, search: _Search, size: int) -> tuple[Stage, str, int]:
        """The stage, rule name and confidence for a unique fit of `size` settlements."""
        cfg = self.config
        fuzzy = self.anchors[credit.id].fuzzy
        if size == 1:
            if search.anchor is None:
                return Stage.S2, "amount_date", cfg.conf_b_amount_only
            if fuzzy:
                return Stage.S2, "utr_edit1", cfg.conf_b_fuzzy_utr
            return Stage.S1, "utr_exact", cfg.conf_exact
        if search.anchor is None:
            return Stage.S3, "subset_amount_date", cfg.conf_b_subset_unanchored
        if fuzzy:
            return Stage.S3, "subset_utr_edit1_anchor", cfg.conf_b_subset_fuzzy_anchor
        return Stage.S3, "subset_utr_anchor", cfg.conf_b_subset_anchored

    def propose(self, stage: Stage, consumed: Set[RecordRef]) -> list[MatchProposal]:
        """One search per credit over every subset size, so a single settlement and a batch
        that both fit are seen together. A credit is matched only if exactly one set of
        settlements fits it and no other credit could want any of them."""
        credits, _, searches, wanted = self._plan(consumed)
        proposals: list[MatchProposal] = []
        for credit in credits:
            search = searches.get(credit.id)
            if search is None or search.unique is None:
                continue
            members = search.unique
            if any(wanted[sid] != {credit.id} for sid in members):
                continue
            natural, rule, conf = self._rule(credit, search, len(members))
            if not self.config.allows(natural, stage):
                continue
            settlements = tuple(self.inputs.settlement_by_id[sid] for sid in members)
            extra: dict[str, JsonValue] = {"utr": search.anchor, "sets_that_fit": 1}
            proposals.append(self._proposal(credit, settlements, natural, rule, conf, extra))
        return proposals

    def _proposal(
        self,
        credit: BankCredit,
        settlements: Sequence[Settlement],
        stage: Stage,
        rule: str,
        confidence: int,
        extra: dict[str, JsonValue],
    ) -> MatchProposal:
        members = sort_refs([bank_ref(credit), *(settlement_ref(s) for s in settlements)])
        parts: list[JsonValue] = [
            {"id": s.id, "amount": s.amount, "date": ist_date(s.created_at).isoformat()}
            for s in sorted(settlements, key=lambda s: s.id)
        ]
        evidence: dict[str, JsonValue] = {
            "credit_amount": credit.amount,
            "value_date": credit.value_date.isoformat(),
            "narration": credit.narration,
            "settlements": parts,
            "settlements_total": sum(s.amount for s in settlements),
            **extra,
        }
        return MatchProposal(
            id=proposal_id(Loop.B, members),
            loop=Loop.B,
            members=members,
            stage=stage,
            rule=rule,
            confidence_bps=confidence,
            evidence=evidence,
            delta=0,
        )

    # -- residue --------------------------------------------------------------------------

    def exceptions(self, consumed: Set[RecordRef]) -> list[ReconException]:
        out: list[ReconException] = []
        covered: set[str] = set()
        cfg = self.config

        def add(
            category: ExceptionCategory,
            records: Iterable[RecordRef],
            at_risk: int,
            diagnosis: str,
            resolution: MatchProposal | None = None,
        ) -> None:
            refs = sort_refs(records)
            out.append(
                ReconException(
                    id=exception_id(Loop.B, category, refs),
                    loop=Loop.B,
                    records=refs,
                    category=category,
                    amount_at_risk=abs(at_risk),
                    diagnosis=diagnosis,
                    proposed_resolution=resolution,
                    status=(
                        ExceptionStatus.NEEDS_REVIEW
                        if resolution is not None
                        else ExceptionStatus.OPEN
                    ),
                )
            )

        def settlements_of(ids: Iterable[str]) -> list[RecordRef]:
            refs: list[RecordRef] = []
            for sid in sorted(set(ids)):
                covered.add(sid)
                refs.append(settlement_ref(self.inputs.settlement_by_id[sid]))
            return refs

        for credit in self.inputs.bank:
            if credit.amount <= 0 and bank_ref(credit) not in consumed:
                add(
                    ExceptionCategory.ORPHAN_BANK_CREDIT,
                    [bank_ref(credit)],
                    0,
                    "credit line for 0 paise; nothing to reconcile it against",
                )

        held_back = self.inputs.quarantined
        credits, named, searches, wanted = self._plan(consumed)
        for credit in credits:
            here = bank_ref(credit)
            anchor = self.anchors[credit.id]
            planned = searches.get(credit.id)
            fits = [sid for sol in planned.solutions for sid in sol] if planned else []
            touched = [settlement_ref(self.inputs.settlement_by_id[s]) for s in anchor.named]
            touched += [settlement_ref(self.inputs.settlement_by_id[s]) for s in fits]
            held = sorted({r.id for r in (here, *touched) if r in held_back})
            if held:
                add(
                    ExceptionCategory.DUPLICATE,
                    [here, *settlements_of([*anchor.named, *fits])],
                    credit.amount,
                    f"{held} held back from matching: conflicting duplicate rows in the "
                    "statement or in the Razorpay rows behind a settlement",
                )
                continue
            # The narration names the payer, or the credit's reference is (near) a real
            # settlement UTR. A reference that matches nothing proves nothing: IMPS and UPI
            # references from other payers look just like UTRs.
            from_razorpay = looks_like_razorpay(credit) or bool(anchor.named)
            if anchor.named and anchor.settlement is None:
                ids = anchor.named
                category = (
                    ExceptionCategory.GARBLED_UTR
                    if anchor.fuzzy
                    else ExceptionCategory.BATCHED_CREDIT_AMBIGUOUS
                )
                add(
                    category,
                    [here, *settlements_of(ids)],
                    credit.amount,
                    f"UTR on the credit could be any of {list(ids)}",
                )
                continue
            if anchor.settlement is not None and named[anchor.settlement] != [credit.id]:
                others = sorted(set(named[anchor.settlement]) - {credit.id})
                add(
                    ExceptionCategory.DUPLICATE,
                    [here, *settlements_of([anchor.settlement])],
                    credit.amount,
                    f"{anchor.settlement} is named by this credit and by {others}",
                )
                continue

            search = self._search(credit, consumed, named, allow_single=True)
            if search.note and not search.complete:
                add(
                    ExceptionCategory.BATCHED_CREDIT_AMBIGUOUS,
                    [here, *settlements_of([search.anchor] if search.anchor else [])],
                    credit.amount,
                    search.note,
                )
                continue
            if not search.complete and not search.solutions:
                add(
                    ExceptionCategory.BATCHED_CREDIT_AMBIGUOUS,
                    [here, *settlements_of([search.anchor] if search.anchor else [])],
                    credit.amount,
                    "the search for settlements that add up to this credit hit its limits "
                    "before finding any; check it by hand",
                )
                continue
            if len(search.solutions) > 1 or (search.solutions and not search.complete):
                listed = "; ".join("+".join(sol) for sol in search.solutions)
                more = "" if search.complete else " (search stopped early; there may be more)"
                add(
                    ExceptionCategory.BATCHED_CREDIT_AMBIGUOUS,
                    [here, *settlements_of(sid for sol in search.solutions for sid in sol)],
                    credit.amount,
                    f"{len(search.solutions)} sets of settlements fit: {listed}{more}",
                )
                continue
            if search.solutions:
                ids = search.solutions[0]
                rivals = sorted({c for sid in ids for c in wanted[sid]} - {credit.id})
                if rivals:
                    add(
                        ExceptionCategory.BATCHED_CREDIT_AMBIGUOUS,
                        [here, *settlements_of(ids)],
                        credit.amount,
                        f"one set of settlements fits, but {rivals} could also use some of them",
                    )
                    continue
                natural, rule, _ = self._rule(credit, search, len(ids))
                category = (
                    ExceptionCategory.BATCHED_CREDIT_AMBIGUOUS
                    if len(ids) > 1
                    else ExceptionCategory.MISSING_UTR
                    if search.anchor is None
                    else ExceptionCategory.GARBLED_UTR
                )
                add(
                    category,
                    [here, *settlements_of(ids)],
                    credit.amount,
                    f"rule {rule} fits {', '.join(ids)}, but stage {natural} is not enabled "
                    "in this run",
                )
                continue
            if search.note:
                add(
                    ExceptionCategory.DUPLICATE
                    if "already matched" in search.note
                    else ExceptionCategory.ORPHAN_BANK_CREDIT,
                    [here, *settlements_of([search.anchor] if search.anchor else [])],
                    credit.amount,
                    search.note,
                )
                continue

            short = self._search(
                credit, consumed, named, slack_from=1, slack=max(0, cfg.max_deduction_paise - 1)
            )
            unfinished = (
                ""
                if short.complete
                else "; the search for a short payout hit its limits, so one may still fit"
            )
            if short.unique is not None and (anchor.settlement is not None or from_razorpay):
                ids = short.unique
                held_ids = sorted(
                    sid
                    for sid in ids
                    if settlement_ref(self.inputs.settlement_by_id[sid]) in held_back
                )
                if held_ids:
                    add(
                        ExceptionCategory.DUPLICATE,
                        [here, *settlements_of(ids)],
                        credit.amount,
                        f"credit is short of {', '.join(ids)}, but {held_ids} are held back: "
                        "conflicting duplicate Razorpay rows behind them",
                    )
                    continue
                settlements = [self.inputs.settlement_by_id[sid] for sid in ids]
                gap = sum(s.amount for s in settlements) - credit.amount
                add(
                    ExceptionCategory.UNEXPLAINED_DEDUCTION,
                    [here, *settlements_of(ids)],
                    gap,
                    f"credit is {gap} paise short of {', '.join(ids)}; no record explains it",
                    self._deduction_proposal(credit, settlements, gap),
                )
                continue
            if anchor.settlement is not None:
                s = self.inputs.settlement_by_id[anchor.settlement]
                gap = s.amount - credit.amount
                category = (
                    ExceptionCategory.UNEXPLAINED_DEDUCTION
                    if gap > 0
                    else ExceptionCategory.GARBLED_UTR
                    if anchor.fuzzy
                    else ExceptionCategory.BATCHED_CREDIT_AMBIGUOUS
                )
                add(
                    category,
                    [here, *settlements_of([s.id])],
                    abs(gap),
                    f"UTR names {s.id} ({s.amount} paise) but the credit is {credit.amount}; "
                    f"no set of settlements explains the difference{unfinished}",
                )
                continue
            if short.solutions and from_razorpay:
                add(
                    ExceptionCategory.UNEXPLAINED_DEDUCTION,
                    [here],
                    credit.amount,
                    f"short of {len(short.solutions)} possible sets of settlements{unfinished}",
                )
            elif not looks_like_razorpay(credit):
                add(
                    ExceptionCategory.ORPHAN_BANK_CREDIT,
                    [here],
                    credit.amount,
                    f"credit from another payer; no Razorpay settlement fits{unfinished}",
                )
            elif anchor.tokens:
                add(
                    ExceptionCategory.GARBLED_UTR,
                    [here],
                    credit.amount,
                    f"reference {anchor.tokens[0]} matches no settlement UTR, and no amount "
                    f"fits{unfinished}",
                )
            else:
                add(
                    ExceptionCategory.MISSING_UTR,
                    [here],
                    credit.amount,
                    f"Razorpay credit with no UTR, and no settlement amount fits{unfinished}",
                )

        for s in self.inputs.settlements:
            ref = settlement_ref(s)
            if ref in consumed or s.id in covered:
                continue
            if ref in held_back:
                add(
                    ExceptionCategory.DUPLICATE,
                    [ref],
                    s.amount,
                    "built from Razorpay rows that appear more than once with different "
                    "contents; its total may be wrong, so it's held back from matching",
                )
                continue
            if s.utr is None:
                note = "not processed by Razorpay yet (no UTR)"
            elif s.amount <= 0:
                note = f"rows net to {s.amount} paise; nothing is paid out"
            else:
                note = "processed, but no bank credit on the statement for it"
            add(ExceptionCategory.UNSETTLED, [ref], s.amount, note)
        return out

    def _deduction_proposal(
        self, credit: BankCredit, settlements: Sequence[Settlement], gap: int
    ) -> MatchProposal:
        members = sort_refs([bank_ref(credit), *(settlement_ref(s) for s in settlements)])
        memo = f"Shortfall on payout of {', '.join(s.id for s in settlements)} ({credit.id})"
        return MatchProposal(
            id=proposal_id(Loop.B, members),
            loop=Loop.B,
            members=members,
            stage=Stage.S3,
            rule="short_credit",
            confidence_bps=self.config.conf_b_subset_unanchored,
            evidence={"credit_amount": credit.amount, "shortfall": gap},
            delta=gap,
            journal_entries=(
                ProposedJournalEntry(
                    debit_account="Bank charges",
                    credit_account="Razorpay settlements receivable",
                    amount=gap,
                    memo=memo,
                    category=ExceptionCategory.UNEXPLAINED_DEDUCTION,
                    links=members,
                ),
            ),
        )
