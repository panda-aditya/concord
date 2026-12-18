"""The noise sweep, the scale run, the charts and the README's generated results block."""

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from concord.eval import charts, experiments, headline
from concord.eval.report import Report, read_report, write_report
from concord.eval.runner import AgentSetup, run_all, run_dataset, versions
from concord.match import MatchConfig
from concord.synth import preset_config
from concord.synth.config import PRESETS

ROOT = Path(__file__).resolve().parents[2]


def test_sweep_knobs_are_the_ones_adversarial_turns_on() -> None:
    knobs = experiments.sweep_knobs()
    top = PRESETS["adversarial"].noise
    assert knobs
    assert all(getattr(top, k) for k in knobs)
    assert "date_lag_days" in knobs
    assert "tie_rate" in knobs


@pytest.mark.parametrize(
    ("knob", "level", "expected"),
    [
        ("date_lag_days", 0, 0),
        ("date_lag_days", 75, 2),  # 3 days × 75% rounds down
        ("date_lag_days", 100, 3),
        ("batching_rate", 50, 0.25),
        ("tie_rate", 25, 0.0375),
        ("adjustment_rate", 75, 0.225),  # not 0.22499999999999998
    ],
)
def test_knob_value(knob: str, level: int, expected: float) -> None:
    assert experiments.knob_value(knob, level) == expected


def test_knob_value_refuses_bad_input() -> None:
    with pytest.raises(ValueError, match="unknown"):
        experiments.knob_value("no_such_knob", 50)
    with pytest.raises(ValueError, match="0 to 100"):
        experiments.knob_value("batching_rate", 101)


def test_sweep_config_changes_only_its_knob() -> None:
    base = preset_config("realistic", 300)
    swept = experiments.sweep_config("utr_garble_rate", 100, 300)
    assert swept.noise.utr_garble_rate == PRESETS["adversarial"].noise.utr_garble_rate
    assert swept.noise.model_copy(update={"utr_garble_rate": base.noise.utr_garble_rate}) == (
        base.noise
    )
    assert swept.model_copy(update={"noise": base.noise, "preset": base.preset}) == base
    assert swept.preset == "realistic+utr_garble_rate@100%"
    assert swept.config_hash() != base.config_hash()


def test_run_dataset_takes_a_custom_config_and_can_skip_the_ablation() -> None:
    synth = experiments.sweep_config("batching_rate", 100, 80)
    run = run_dataset(synth.preset, 3, 80, synth=synth, ablation=False)
    assert run.synth_config_hash == synth.config_hash()
    assert [step.stages for step in run.ablation] == ["S1+S2+S3"]
    full = run_dataset("realistic", 3, 80)
    assert len(full.ablation) == 3
    with pytest.raises(ValueError, match="n_orders"):
        run_dataset(synth.preset, 3, 81, synth=synth)


def test_a_small_sweep_pools_each_point() -> None:
    report = experiments.run_sweep([1, 2], 60, "now", ["batching_rate"], (0, 100))
    assert [(p.knob, p.level_pct, p.value) for p in report.points] == [
        ("batching_rate", 0, "0.0"),
        ("batching_rate", 100, "0.5"),
    ]
    for point in report.points:
        assert point.summary["datasets"] == 2
        assert 0 < point.summary["match_rate_bps"] <= point.summary["ceiling_bps"] <= 10_000
    text = experiments.render_sweep(report)
    assert "| `batching_rate` | 100% | 0.5 |" in text
    assert "seeds 1, 2 (2 datasets of 60 orders)" in text
    # The JSON round-trips, which `concord charts` relies on.
    again = experiments.SweepReport.model_validate_json(report.model_dump_json())
    assert again == report


def test_scale_point_takes_medians_and_sizes_by_records() -> None:
    assert experiments.orders_for(1_000) == 456
    assert experiments.orders_for(1) == 1
    report = experiments.run_scale("realistic", 5, "now", targets=(200,), repeats=3)
    (point,) = report.points
    assert point.n_orders == experiments.orders_for(200)
    assert point.repeats == 3
    assert set(point.stage_ms) == {"S1", "S1+S2", "S1+S2+S3"}
    assert 150 <= point.records <= 250
    assert "| Records | Orders | Repeats |" in experiments.render_scale(report)
    with pytest.raises(ValueError, match="repeats"):
        experiments.scale_point("realistic", 5, 200, 0)


@pytest.mark.parametrize(
    ("value", "places", "expected"),
    [
        (9123, 1, "91.2%"),
        (9125, 1, "91.3%"),
        (10_000, 0, "100%"),
        (9999, 2, "99.99%"),
        (5, 1, "0.1%"),
    ],
)
def test_pct_rounds_half_up(value: int, places: int, expected: str) -> None:
    assert charts.pct(value, places) == expected


def _report(runs: list, agent: AgentSetup | None) -> Report:  # type: ignore[type-arg]
    config = MatchConfig()
    return Report(
        report_id="eval_test" + ("_agent" if agent else ""),
        generated_at="now",
        versions=versions(agent),
        match_config_hash=config.config_hash(),
        match_config=config.model_dump(mode="json"),
        presets=("easy", "hard"),
        seeds=(1, 2),
        n_orders=60,
        machine={"cpu": "test cpu"},
        runs=tuple(runs),
    )


@pytest.fixture(scope="module")
def reports() -> tuple[Report, Report]:
    plain = run_all(("easy", "hard"), (1, 2), 60)
    with_agent = run_all(("easy", "hard"), (1, 2), 60, agent=AgentSetup(None))
    return _report(plain, None), _report(with_agent, AgentSetup(None))


def _parses(svg: str) -> ET.Element:
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    return root


def test_charts_are_well_formed_svg(reports: tuple[Report, Report]) -> None:
    _, with_agent = reports
    rows = charts.ablation_rows(with_agent)
    assert [preset for preset, _, _ in rows] == ["easy", "hard"]
    assert [name for name, _ in rows[0][1]] == ["S1", "S1+S2", "S1+S2+S3", "S1+S2+S3+agent"]
    _parses(charts.ablation_svg(rows, "subtitle & <escaped>"))
    sweep = experiments.run_sweep([1], 60, "now", ["tie_rate", "orphan_rate"], (0, 50, 100))
    _parses(charts.sweep_svg(sweep))
    scale = experiments.run_scale("realistic", 5, "now", targets=(100, 300), repeats=1)
    _parses(charts.scale_svg(scale))


def test_ablation_bars_start_at_zero() -> None:
    """A bar's length is its value: a low S1 rate must not vanish below a cut-off axis."""
    svg = charts.ablation_svg([("adversarial", [("S1", 4_000), ("S1+S2", 8_000)], 8_500)], "")
    assert ">0%<" in svg
    assert ">100%<" in svg


def test_read_report_round_trips_write_report(
    tmp_path: Path, reports: tuple[Report, Report]
) -> None:
    plain, _ = reports
    write_report(plain, tmp_path)
    assert read_report(tmp_path / "report.json") == plain


def test_headline_pools_both_reports(reports: tuple[Report, Report]) -> None:
    plain, with_agent = reports
    h = headline.build_headline(plain, with_agent)
    assert [p.preset for p in h.presets] == ["easy", "hard"]
    assert all(p.datasets == 2 for p in h.presets)
    block = headline.render_results(h)
    assert block.startswith(headline.START)
    assert block.endswith(headline.END)
    readme = f"intro\n{headline.START}\nold\n{headline.END}\noutro\n"
    updated = headline.replace_block(readme, block)
    assert updated.startswith("intro\n")
    assert updated.endswith("\noutro\n")
    assert headline.current_block(updated) == block
    with pytest.raises(ValueError, match="different presets"):
        headline.build_headline(plain, with_agent.model_copy(update={"seeds": (1,)}))
    with pytest.raises(ValueError, match="without the agent"):
        headline.build_headline(plain, plain)
    with pytest.raises(ValueError, match="markers"):
        headline.replace_block("no markers here", block)


def test_readme_results_match_the_committed_summary() -> None:
    """Phase 9's acceptance criterion: the README's numbers are the latest report's."""
    summary = ROOT / "docs" / "results" / "headline.json"
    h = headline.Headline.model_validate_json(summary.read_text(encoding="utf-8"))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert headline.current_block(readme) == headline.render_results(h)
