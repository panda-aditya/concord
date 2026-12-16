"""The controller agent: evidence, tools, policy, the bounded loop and the model-down path."""

import http.server
import json
import sqlite3
import threading
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from builders import at, credit, inputs, ledger, payment, settlement

from concord.agent import AgentPolicy, AgentRun, run_agent
from concord.agent.evidence import Residue, edit_distance, receipt_distance
from concord.agent.policy import judge
from concord.agent.tools import Tools
from concord.eval.metrics import agent_metrics, check_coverage
from concord.eval.report import Report, preset_summary, render_markdown
from concord.eval.runner import AGENT_STEP, AgentSetup, machine, run_dataset, versions
from concord.ingest.ledger import parse_ledger_csv
from concord.llm import LLMClient, LLMRequest, LLMUnavailableError, OllamaProvider
from concord.llm.testing import DownProvider, ScriptedProvider
from concord.match import MatchConfig, ReconInputs, inputs_from_texts, run_matcher
from concord.match.pipeline import MatchResult
from concord.models import (
    ExceptionStatus,
    LedgerEntry,
    LedgerStatus,
    Loop,
    MatchProposal,
    RecordKind,
    RecordRef,
    Stage,
)
from concord.store import SqliteStore
from concord.synth import generate, preset_config
from concord.synth.writer import dataset_texts

Answer = Callable[[LLMRequest], str]


def _case(request: LLMRequest) -> dict[str, object]:
    return json.loads(request.messages[1].content.removeprefix("Case file:\n"))


def oracle(confidence: int = 9_500) -> Answer:
    """A model that proposes the pairing the evidence marks unique, and otherwise asks for
    review."""

    def answer(request: LLMRequest) -> str:
        candidates = _case(request).get("search_candidates", [])
        assert isinstance(candidates, list)
        for c in candidates:
            if isinstance(c, dict) and c.get("only_candidate_on_both_sides"):
                return json.dumps(
                    {
                        "action": "propose_match",
                        "members": c["members"],
                        "confidence_bps": confidence,
                        "diagnosis": "receipt typo; amounts and timing agree",
                    }
                )
        return json.dumps({"action": "needs_review", "diagnosis": "nothing unique"})

    return answer


def proposes(members: list[str], confidence: int = 9_500) -> Answer:
    """A model that proposes the same members whatever it's shown."""
    reply = {
        "action": "propose_match",
        "members": members,
        "confidence_bps": confidence,
        "diagnosis": "I am sure",
    }
    return lambda request: json.dumps(reply)


def client(answer: Answer) -> LLMClient:
    return LLMClient(ScriptedProvider(answer))


# -- a hand-built residue ------------------------------------------------------------------
#
# L1's receipt INV-000874 is a typo for INV-000074 (its real order, pay_1, paid 9 minutes
# later). The matcher won't take the near-match because pay_3, a day later, has the same
# amount, so the amount is no evidence to it. pay_3 is matched to L3 exactly.


def typo_inputs(
    status: LedgerStatus = LedgerStatus.PAID, extra: tuple[LedgerEntry, ...] = ()
) -> ReconInputs:
    return inputs(
        ledger=(
            ledger("L1", "INV-000874", 199_900, when=at(), status=status),
            ledger("L3", "INV-000555", 199_900, when=at(1)),
            *extra,
        ),
        txns=(
            payment("pay_1", 199_900, order_id="order_1", receipt="INV-000074", when=at(0, 9)),
            payment("pay_3", 199_900, order_id="order_3", receipt="INV-000555", when=at(1, 5)),
        ),
    )


def _ids(proposals: tuple[MatchProposal, ...]) -> list[list[str]]:
    return [[r.id for r in p.members] for p in proposals]


def _run(
    recon: ReconInputs, answer: Answer | None, policy: AgentPolicy | None = None
) -> tuple[MatchResult, AgentRun]:
    result = run_matcher(recon)
    agent = run_agent(recon, result, client(answer) if answer else None, policy=policy)
    return result, agent


def test_matcher_leaves_the_typo_pair_for_the_agent() -> None:
    result = run_matcher(typo_inputs())
    assert _ids(result.accepted) == [["L3", "pay_3"]]


def test_agent_resolves_a_unique_paid_pairing() -> None:
    result, agent = _run(typo_inputs(), oracle())
    assert _ids(agent.accepted) == [["L1", "pay_1"]]
    (match,) = agent.accepted
    assert match.stage is Stage.AGENT
    assert match.rule == "agent_residue_pair"
    assert match.delta == 0
    final = agent.result
    assert len(final.accepted) == len(result.accepted) + 1
    assert final.exceptions == ()
    assert {(f.loop, f.stage): f.records for f in final.funnel}[(Loop.A, Stage.AGENT)] == 2
    (decision,) = [d for d in agent.decisions if d.asked_model]
    assert decision.status is ExceptionStatus.AUTO_RESOLVED
    assert [s.kind for s in decision.steps] == ["model", "gate", "policy"]


def test_open_ledger_entry_is_proposed_but_not_auto_resolved() -> None:
    _, agent = _run(typo_inputs(LedgerStatus.OPEN), oracle())
    assert agent.accepted == ()
    (exc, *_) = [
        e
        for e in agent.result.exceptions
        if RecordRef(kind=RecordKind.LEDGER, id="L1") in e.records
    ]
    assert exc.status is ExceptionStatus.NEEDS_REVIEW
    assert exc.proposed_resolution is not None
    assert [r.id for r in exc.proposed_resolution.members] == ["L1", "pay_1"]
    (decision,) = [d for d in agent.decisions if d.asked_model]
    assert any("not marked paid" in r for r in decision.reasons)


def test_low_model_confidence_is_not_auto_resolved() -> None:
    _, agent = _run(typo_inputs(), oracle(confidence=5_000))
    assert agent.accepted == ()
    (decision,) = [d for d in agent.decisions if d.asked_model]
    assert any("confidence" in r for r in decision.reasons)


def test_a_second_fitting_ledger_entry_blocks_auto_resolution() -> None:
    rival = ledger("L4", "INV-000075", 199_900, when=at(0, 2))
    recon = typo_inputs(extra=(rival,))
    residue = Residue(
        recon, MatchConfig(), {r for p in run_matcher(recon).accepted for r in p.members}
    )
    assert residue.unique_pairs() == []
    # Even a model that insists can't get it accepted.
    _, agent = _run(recon, proposes(["L1", "pay_1"]))
    assert agent.accepted == ()
    decisions = [d for d in agent.decisions if d.asked_model]
    assert decisions
    assert all(d.status is ExceptionStatus.NEEDS_REVIEW for d in decisions)
    assert any("another leftover record" in r for d in decisions for r in d.reasons)


def test_a_proposal_outside_the_case_is_refused() -> None:
    # pay_3 is already matched to L3: not part of L1's case.
    _, agent = _run(typo_inputs(), proposes(["L1", "pay_3"]))
    assert agent.accepted == ()
    (decision,) = [d for d in agent.decisions if d.asked_model]
    assert decision.status is ExceptionStatus.NEEDS_REVIEW
    assert decision.proposal is None
    assert any("outside this case" in r for r in decision.reasons)


def test_a_decision_on_one_case_cannot_accept_another_case() -> None:
    # Two typo pairs, far apart in time: two cases. A model that names the second pair while
    # looking at the first gets nothing for the first; the second case is decided on its own.
    second = inputs(
        ledger=(ledger("L2", "INV-000962", 349_900, when=at(5)),),
        txns=(payment("pay_2", 349_900, order_id="order_2", receipt="INV-000092", when=at(5, 4)),),
    )
    recon = typo_inputs()
    recon = inputs(
        ledger=(*recon.ledger, *second.ledger),
        txns=(*recon.txns, *second.txns),
    )
    _, agent = _run(recon, proposes(["L2", "pay_2"]))
    assert _ids(agent.accepted) == [["L2", "pay_2"]]
    (l1,) = [d for d in agent.decisions if RecordRef(kind=RecordKind.LEDGER, id="L1") in d.records]
    assert l1.status is ExceptionStatus.NEEDS_REVIEW
    assert any("outside this case" in r for r in l1.reasons)


def _quarantined_pay_1() -> ReconInputs:
    recon = typo_inputs()
    held = frozenset({RecordRef(kind=RecordKind.RAZORPAY_TXN, id="pay_1")})
    return inputs(ledger=recon.ledger, txns=recon.txns, conflicts=held)


def test_gate_blocks_a_proposal_with_a_quarantined_record() -> None:
    _, agent = _run(_quarantined_pay_1(), proposes(["L1", "pay_1"]))
    assert agent.accepted == ()
    assert len(agent.gate_rejects) == 1
    assert any("held back" in r for r in agent.gate_rejects[0].reasons)
    assert len(agent.result.gate_rejects) == 1
    (decision,) = [d for d in agent.decisions if d.asked_model]
    assert decision.gate_rejected
    assert decision.status is ExceptionStatus.NEEDS_REVIEW


def test_a_suggestion_for_review_is_gated_too() -> None:
    def review(request: LLMRequest) -> str:
        reply = {"action": "needs_review", "members": ["L1", "pay_1"], "diagnosis": "check"}
        return json.dumps(reply)

    _, agent = _run(_quarantined_pay_1(), review)
    (decision,) = [d for d in agent.decisions if d.asked_model]
    assert decision.gate_rejected
    assert decision.proposal is None
    assert all(e.proposed_resolution is None for e in agent.result.exceptions)


def test_a_quarantined_rival_still_blocks_a_clean_pairing() -> None:
    # L2 fits pay_1 as well as L1 does, but L2 is quarantined. It may be pay_1's real entry,
    # so L1 + pay_1 is not unique.
    rival = ledger("L2", "INV-000075", 199_900, when=at(0, 3))
    recon = typo_inputs(extra=(rival,))
    held = frozenset({RecordRef(kind=RecordKind.LEDGER, id="L2")})
    recon = inputs(ledger=recon.ledger, txns=recon.txns, conflicts=held)
    residue = Residue(recon, MatchConfig(), set())
    (l1,) = residue.orders_for(recon.ledger_by_id["L1"])
    assert not residue.unique(l1)
    (l2,) = residue.orders_for(rival)
    assert any("quarantined" in b for b in l2.blockers)
    _, agent = _run(recon, oracle())
    assert agent.accepted == ()


def test_the_ledgers_explicit_order_id_wins() -> None:
    # L1 names order_9, so pay_1 (order_1) is not its order whatever the receipts say.
    recon = typo_inputs()
    named = ledger("L1", "INV-000874", 199_900, when=at(), order_id="order_9")
    recon = inputs(ledger=(named, *recon.ledger[1:]), txns=recon.txns)
    assert Residue(recon, MatchConfig(), set()).orders_for(named) == []
    _, agent = _run(recon, proposes(["L1", "pay_1"]))
    assert agent.accepted == ()


def test_another_entry_naming_the_order_blocks_the_pairing() -> None:
    # L5 names order_1 explicitly (with the wrong amount, so the matcher can't take it).
    claim = ledger("L5", "INV-000999", 150_000, when=at(0, 1), order_id="order_1")
    recon = typo_inputs(extra=(claim,))
    residue = Residue(recon, MatchConfig(), set())
    (candidate,) = residue.orders_for(recon.ledger_by_id["L1"])
    assert any("named by ledger entries ['L5']" in b for b in candidate.blockers)
    assert all(c.entry.id != "L1" for c in residue.unique_pairs())
    _, agent = _run(recon, oracle())
    assert agent.accepted == ()


def test_a_fee_anomaly_is_never_auto_resolved() -> None:
    recon = typo_inputs()
    odd_fee = payment(
        "pay_1", 199_900, order_id="order_1", receipt="INV-000074", when=at(0, 9), fee=(3_998, 0)
    )
    recon = inputs(ledger=recon.ledger, txns=(odd_fee, *recon.txns[1:]))
    (candidate,) = Residue(recon, MatchConfig(), set()).orders_for(recon.ledger_by_id["L1"])
    assert candidate.blockers, "the fee anomaly blocks auto-resolution"
    _, agent = _run(recon, oracle())
    assert agent.accepted == ()
    (decision,) = [d for d in agent.decisions if d.asked_model]
    assert decision.status is ExceptionStatus.NEEDS_REVIEW
    assert any("fee" in r.lower() for r in decision.reasons)


def test_the_payment_window_is_exact_not_rounded() -> None:
    late = payment(
        "pay_1",
        199_900,
        order_id="order_1",
        receipt="INV-000074",
        when=at(0, 60) + timedelta(seconds=59),
    )
    recon = typo_inputs()
    recon = inputs(ledger=recon.ledger, txns=(late, *recon.txns[1:]))
    assert Residue(recon, MatchConfig(), set()).orders_for(recon.ledger_by_id["L1"]) == []


def test_made_up_record_ids_go_to_review() -> None:
    _, agent = _run(typo_inputs(), proposes(["L1", "pay_nope"]))
    assert agent.accepted == ()
    (decision,) = [d for d in agent.decisions if d.asked_model]
    assert decision.status is ExceptionStatus.NEEDS_REVIEW
    assert any("don't exist" in r for r in decision.reasons)


def test_invalid_replies_twice_go_to_review() -> None:
    _, agent = _run(typo_inputs(), lambda r: "I think L1 goes with pay_1")
    assert agent.accepted == ()
    (decision,) = [d for d in agent.decisions if d.asked_model]
    assert decision.status is ExceptionStatus.NEEDS_REVIEW
    assert "invalid twice" in decision.diagnosis
    assert agent.llm is not None
    assert agent.llm.invalid == 2


def test_model_can_call_a_tool_before_answering() -> None:
    def answer(request: LLMRequest) -> str:
        if not any(m.content.startswith("Tool result") for m in request.messages):
            return json.dumps(
                {"action": "call_tool", "tool_name": "compute_delta", "tool_arg": "L1,pay_1"}
            )
        return oracle()(request)

    _, agent = _run(typo_inputs(), answer)
    assert _ids(agent.accepted) == [["L1", "pay_1"]]
    (decision,) = [d for d in agent.decisions if d.asked_model]
    assert decision.tool_calls == 1
    assert decision.turns == 2
    tool_step = next(s for s in decision.steps if s.kind == "tool")
    result = tool_step.detail["result"]
    assert isinstance(result, dict)
    assert result["gate_passes"] is True


def test_turn_budget_ends_a_cluster_unresolved() -> None:
    always_tool = lambda r: json.dumps(  # noqa: E731
        {"action": "call_tool", "tool_name": "search_candidates", "tool_arg": "L1"}
    )
    _, agent = _run(typo_inputs(), always_tool, AgentPolicy(max_turns=3, max_tool_calls=1))
    (decision,) = [d for d in agent.decisions if d.asked_model]
    assert decision.status is ExceptionStatus.UNRESOLVED
    assert decision.turns == 3
    assert decision.tool_calls == 1
    assert agent.budget_exhausted == 1


def test_run_budget_leaves_clusters_unresolved() -> None:
    _, agent = _run(typo_inputs(), oracle(), AgentPolicy(max_llm_calls=0))
    assert agent.accepted == ()
    assert agent.budget_exhausted == 1
    statuses = {e.status for e in agent.result.exceptions}
    assert ExceptionStatus.UNRESOLVED in statuses
    assert not any(d.asked_model for d in agent.decisions), "no request was made"


def test_the_budget_counts_the_retry() -> None:
    replies = iter(["not json", None])
    right = oracle()

    def answer(request: LLMRequest) -> str:
        reply = next(replies)
        return reply if reply is not None else right(request)

    _, agent = _run(typo_inputs(), answer, AgentPolicy(max_llm_calls=1))
    assert agent.accepted == ()
    assert agent.budget_exhausted == 1
    assert agent.llm is not None
    assert agent.llm.fresh == 1


def test_the_extended_run_has_its_own_id(tmp_path: Path) -> None:
    result, agent = _run(typo_inputs(), oracle())
    assert agent.base_run_id == result.run_id
    assert agent.result.base_run_id == result.run_id
    assert agent.result.run_id != result.run_id
    _, again = _run(typo_inputs(), oracle())
    assert again.result.run_id == agent.result.run_id
    _, down = _run(typo_inputs(), None)
    assert down.result.run_id not in (result.run_id, agent.result.run_id)
    store = SqliteStore(tmp_path / "runs.db")
    for run in (result, agent.result, down.result):
        store.save_run(run)
    assert len(store.list_runs()) == 3


def test_a_run_stored_before_base_run_id_existed_can_be_saved_again(tmp_path: Path) -> None:
    result, _ = _run(typo_inputs(), None)
    store = SqliteStore(tmp_path / "runs.db")
    store.save_run(result)
    old = json.loads(result.model_dump_json())
    del old["base_run_id"]
    with sqlite3.connect(tmp_path / "runs.db") as db:
        db.execute("UPDATE runs SET result_json = ?", (json.dumps(old, separators=(",", ":")),))
    store.save_run(result)  # no "already stored with different content"


def test_without_a_client_everything_goes_to_review() -> None:
    result, agent = _run(typo_inputs(), None)
    assert agent.accepted == ()
    assert agent.result.accepted == result.accepted
    assert all(e.status is ExceptionStatus.NEEDS_REVIEW for e in agent.result.exceptions)


def test_loop_b_proposals_are_never_auto_resolved() -> None:
    recon = inputs(
        settlements=(settlement("setl_1", 5_000, utr="UTR1"),),
        bank=(credit("bnk_1", 5_000),),
    )
    residue = Residue(recon, MatchConfig(), set())
    proposal = MatchProposal(
        id="MB-x",
        loop=Loop.B,
        members=(
            RecordRef(kind=RecordKind.SETTLEMENT, id="setl_1"),
            RecordRef(kind=RecordKind.BANK_CREDIT, id="bnk_1"),
        ),
        stage=Stage.AGENT,
        rule="agent_proposal",
        confidence_bps=10_000,
    )
    verdict = judge(proposal, 10_000, residue, AgentPolicy())
    assert not verdict.auto
    assert "never auto-resolves Loop B" in verdict.reasons[0]


@pytest.mark.parametrize("kept_first", [True, False])
def test_a_dropped_conflicting_copy_is_still_a_rival(kept_first: bool) -> None:
    # Two copies of L2 disagree on the amount; ingest keeps one. Whichever it keeps, the copy
    # that fits pay_1 competes with L1, so L1 + pay_1 is not unique.
    fits = ledger("L2", "INV-000075", 199_900, when=at(0, 3))
    other = ledger("L2", "INV-000075", 170_000, when=at(0, 3))
    kept, dropped = (other, fits) if kept_first else (fits, other)
    base = typo_inputs()
    recon = ReconInputs(
        ledger=(*base.ledger, kept),
        txns=base.txns,
        settlements=(),
        bank=(),
        conflicts=frozenset({RecordRef(kind=RecordKind.LEDGER, id="L2")}),
        ledger_variants=(dropped,),
    )
    residue = Residue(recon, MatchConfig(), set())
    (l1,) = residue.orders_for(recon.ledger_by_id["L1"])
    assert not residue.unique(l1)
    _, agent = _run(recon, oracle())
    assert agent.accepted == ()


def test_ingest_keeps_the_dropped_copy_of_a_conflict() -> None:
    header = "id,receipt,amount_due,created_at,status\n"
    text = (
        header
        + "L2,INV-000075,1700.00,2026-03-02T10:03:00+00:00,paid\n"
        + "L2,INV-000075,1999.00,2026-03-02T10:03:00+00:00,paid\n"
    )
    parsed = parse_ledger_csv(text)
    assert [e.amount_due for e in parsed.records] == [170_000]
    assert [e.amount_due for e in parsed.variants] == [199_900]


def test_a_loop_b_suggestion_must_stay_inside_the_case() -> None:
    from concord.agent.controller import _outside_cluster  # pyright: ignore[reportPrivateUsage]

    credit_ref = RecordRef(kind=RecordKind.BANK_CREDIT, id="bnk_1")
    in_case = RecordRef(kind=RecordKind.SETTLEMENT, id="setl_1")
    elsewhere = RecordRef(kind=RecordKind.SETTLEMENT, id="setl_9")
    cluster = SimpleNamespace(loop=Loop.B, records=(in_case, credit_ref))
    residue = Residue(inputs(), MatchConfig(), set())

    def proposal(*members: RecordRef) -> MatchProposal:
        return MatchProposal(
            id="MB-x",
            loop=Loop.B,
            members=members,
            stage=Stage.AGENT,
            rule="agent_proposal",
            confidence_bps=9_000,
        )

    assert _outside_cluster(proposal(in_case, credit_ref), cluster, residue) == []  # type: ignore[arg-type]
    assert _outside_cluster(proposal(elsewhere, credit_ref), cluster, residue) == ["setl_9"]  # type: ignore[arg-type]


def test_a_turn_without_a_request_is_not_counted() -> None:
    def tool_first(request: LLMRequest) -> str:
        return json.dumps(
            {"action": "call_tool", "tool_name": "lookup_ledger", "tool_arg": "INV-000874"}
        )

    _, agent = _run(typo_inputs(), tool_first, AgentPolicy(max_llm_calls=1))
    (decision,) = [d for d in agent.decisions if d.asked_model]
    assert decision.status is ExceptionStatus.UNRESOLVED
    assert decision.turns == 1
    assert decision.tool_calls == 1


# -- the model is down ---------------------------------------------------------------------


@pytest.fixture(scope="module")
def hard_small() -> tuple[ReconInputs, MatchResult, object]:
    dataset = generate(preset_config("hard", 200), 0)
    texts = dataset_texts(dataset)
    recon = inputs_from_texts(texts["ledger.csv"], texts["recon.json"], texts["bank.csv"])
    return recon, run_matcher(recon), dataset.truth


def test_model_down_keeps_deterministic_matches_and_marks_the_residue(
    hard_small: tuple[ReconInputs, MatchResult, object],
) -> None:
    recon, result, truth = hard_small
    down = DownProvider()
    agent = run_agent(recon, result, LLMClient(down))
    assert down.calls == 1, "the agent stops asking once the model is down"
    assert not agent.available
    assert agent.accepted == ()
    assert agent.result.accepted == result.accepted
    assert agent.result.exceptions
    assert all(e.status is ExceptionStatus.NEEDS_REVIEW for e in agent.result.exceptions)
    marked = [e for e in agent.result.exceptions if e.diagnosis.endswith("(agent unavailable)")]
    assert len(marked) >= 6  # every cluster that would have gone to the model
    check_coverage(recon, agent.result, truth)  # type: ignore[arg-type]


def test_after_an_outage_every_case_is_marked_whatever_its_order() -> None:
    # A0's case comes before L1's (which fails) and has no candidate: still marked.
    orphan = ledger("A0", "INV-000111", 55_500, when=at(2))
    recon = typo_inputs(extra=(orphan,))
    agent = run_agent(recon, run_matcher(recon), LLMClient(DownProvider()))
    (a0,) = [e for e in agent.result.exceptions if e.records[0].id == "A0"]
    assert a0.diagnosis.endswith("(agent unavailable)")


def test_after_an_outage_every_later_case_is_marked() -> None:
    # L9 has no candidate at all, and its case comes after L1's, which fails.
    orphan = ledger("L9", "INV-000999", 77_700, when=at(3))
    recon = typo_inputs(extra=(orphan,))
    agent = run_agent(recon, run_matcher(recon), LLMClient(DownProvider()))
    (l9,) = [e for e in agent.result.exceptions if e.records[0].id == "L9"]
    assert l9.diagnosis.endswith("(agent unavailable)")


def test_a_reply_cut_off_mid_stream_is_an_outage() -> None:
    class CutOff(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "1000")
            self.end_headers()
            self.wfile.write(b'{"message": {"con')
            self.wfile.flush()
            self.close_connection = True

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), CutOff)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host = f"http://127.0.0.1:{server.server_address[1]}"
        recon = typo_inputs()
        result = run_matcher(recon)
        agent = run_agent(recon, result, LLMClient(OllamaProvider(host=host, timeout_s=5)))
    finally:
        server.shutdown()
        server.server_close()
    assert not agent.available
    assert agent.result.accepted == result.accepted
    assert all(e.status is ExceptionStatus.NEEDS_REVIEW for e in agent.result.exceptions)


def test_an_error_reply_cut_off_mid_body_is_an_outage() -> None:
    class Broken(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(503)
            self.send_header("Content-Length", "1000")
            self.end_headers()
            self.wfile.write(b"overloade")
            self.wfile.flush()
            self.close_connection = True

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Broken)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        provider = OllamaProvider(host=f"http://127.0.0.1:{server.server_address[1]}", timeout_s=5)
        with pytest.raises(LLMUnavailableError, match="HTTP 503"):
            provider.complete(LLMRequest(messages=(), schema={}))
    finally:
        server.shutdown()
        server.server_close()


def test_agent_on_generated_data_accepts_only_true_matches(
    hard_small: tuple[ReconInputs, MatchResult, object],
) -> None:
    recon, result, truth = hard_small
    agent = run_agent(recon, result, client(oracle()))
    check_coverage(recon, agent.result, truth)  # type: ignore[arg-type]
    metrics = agent_metrics(agent, truth)  # type: ignore[arg-type]
    assert metrics.auto_resolved == 6
    assert metrics.false_accepts == 0
    assert metrics.gate_rejects == 0
    assert all(e.status is not ExceptionStatus.OPEN for e in agent.result.exceptions)
    again = run_agent(recon, result, client(oracle()))
    assert again.model_dump_json() == agent.model_dump_json()


def test_eval_adds_the_agent_as_an_ablation_step() -> None:
    setup = AgentSetup(client(oracle()))
    run = run_dataset("hard", 0, 200, agent=setup)
    assert run.ablation[-1].stages == AGENT_STEP
    assert run.ablation[-1].records_matched > run.ablation[-2].records_matched
    assert run.agent is not None
    assert run.agent.auto_resolved == 6
    assert run.agent.false_accepts == 0
    assert run.agent_run_id is not None
    assert run.agent_run_id != run.run_id
    added = run.ablation[-1].records_matched - run.ablation[-2].records_matched
    assert run.metrics.funnel.get("A:agent") == added
    report = Report(
        report_id="eval_test",
        generated_at="now",
        versions=versions(setup),
        match_config_hash="x" * 64,
        match_config={},
        presets=("hard",),
        seeds=(0,),
        n_orders=200,
        machine=machine(),
        runs=(run,),
    )
    text = render_markdown(report)
    assert "## Agent" in text
    assert AGENT_STEP in text
    assert "scripted:scripted" in text


def test_no_auto_resolutions_has_no_false_accept_rate() -> None:
    setup = AgentSetup(LLMClient(DownProvider()))
    run = run_dataset("hard", 0, 200, agent=setup)
    assert run.agent is not None
    assert run.agent.auto_resolved == 0
    assert run.agent.false_accept_rate_bps is None
    assert run.agent.needs_review > 0, "triaged and outage clusters count as left for review"
    report = Report(
        report_id="eval_test",
        generated_at="now",
        versions=versions(setup),
        match_config_hash="x" * 64,
        match_config={},
        presets=("hard",),
        seeds=(0,),
        n_orders=200,
        machine=machine(),
        runs=(run,),
    )
    summary = preset_summary([run])
    assert "agent_false_accept_rate_bps" not in summary
    assert "0 (n/a)" in render_markdown(report)
    total_ms = run.ingest_ms + run.match_ms + run.agent_ms
    records = sum(loop.records for loop in run.metrics.loops)
    expected = 0 if total_ms == 0 else records * 1000 // total_ms
    assert summary["records_per_second"] == expected, "throughput includes the agent's time"


# -- evidence and tools --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "distance"),
    [
        ("INV874", "INV74", 1),
        ("abc", "abc", 0),
        ("abcd", "abdc", 1),
        ("1234", "1299", 2),
        ("12", "123456", 3),
    ],
)
def test_edit_distance(a: str, b: str, distance: int) -> None:
    assert edit_distance(a, b, cap=2) == min(distance, 3)


def test_receipt_distance_ignores_format() -> None:
    assert receipt_distance("INV-000123", "inv-123", 2) == 0
    assert receipt_distance("INV-000874", "INV-000074", 2) == 1
    assert receipt_distance("---", "INV-1", 2) == 3


def test_tools_answer_with_errors_not_exceptions() -> None:
    recon = typo_inputs()
    consumed = {r for p in run_matcher(recon).accepted for r in p.members}
    tools = Tools(recon, MatchConfig(), consumed, Residue(recon, MatchConfig(), consumed))
    assert "error" in tools.call("rm_rf", "x")
    assert "error" in tools.call("search_candidates", "nobody")
    assert "error" in tools.call("compute_delta", "L1")
    found = tools.call("search_candidates", "pay_1")
    candidates = found["candidates"]
    assert isinstance(candidates, list)
    assert len(candidates) == 1
    delta = tools.call("compute_delta", "L1, pay_3")
    assert delta["gate_passes"] is False
    lookup = tools.call("lookup_ledger", "INV-000074")
    assert lookup["found"] == 1


def test_loop_b_tools() -> None:
    recon = inputs(
        settlements=(
            settlement("setl_1", 3_000, utr="1793771213UCPBEK"),
            settlement("setl_2", 2_000, utr="1793771999ZZZZZZ"),
        ),
        bank=(credit("bnk_1", 5_000, day=1, narration="NEFT-RAZORPAY 1793771213UCPBEK"),),
    )
    tools = Tools(recon, MatchConfig(), set(), Residue(recon, MatchConfig(), set()))
    assert tools.call("find_subsets", "bnk_1")["sets_that_fit"] == [["setl_1", "setl_2"]]
    parsed = tools.call("parse_narration", "bnk_1")
    assert parsed["settlements_named_exactly"] == ["setl_1"]
    breakdown = tools.call("get_settlement_breakdown", "setl_1")
    assert breakdown["amount"] == 3_000
    window = tools.call("search_candidates", "bnk_1")
    assert window["in_window"] == 2
