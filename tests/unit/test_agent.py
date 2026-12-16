"""The controller agent: evidence, tools, policy, the bounded loop and the model-down path."""

import json
from collections.abc import Callable

import pytest
from builders import at, credit, inputs, ledger, payment, settlement

from concord.agent import AgentPolicy, AgentRun, run_agent
from concord.agent.evidence import Residue, edit_distance, receipt_distance
from concord.agent.policy import judge
from concord.agent.tools import Tools
from concord.eval.metrics import agent_metrics, check_coverage
from concord.eval.report import Report, render_markdown
from concord.eval.runner import AGENT_STEP, AgentSetup, machine, run_dataset, versions
from concord.llm import LLMClient, LLMRequest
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


def test_gate_blocks_a_proposal_that_reuses_a_matched_record() -> None:
    _, agent = _run(typo_inputs(), proposes(["L1", "pay_3"]))
    assert agent.accepted == ()
    assert len(agent.gate_rejects) == 1
    assert any("already matched" in r for r in agent.gate_rejects[0].reasons)
    assert len(agent.result.gate_rejects) == 1
    (decision,) = [d for d in agent.decisions if d.asked_model]
    assert decision.gate_rejected
    assert decision.status is ExceptionStatus.NEEDS_REVIEW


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
