"""The noise sweep, the scale run, the charts and the README's generated results block."""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from pydantic import ValidationError

from concord.cli import main
from concord.eval import charts, experiments, headline
from concord.eval.report import Report, read_report, seed_label, write_report
from concord.eval.runner import AgentSetup, run_all, run_dataset, versions
from concord.eval.score import format_bps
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
    assert "seeds 1–2 (2 datasets of 60 orders)" in text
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


def _bar_heights(svg: str, fill: str) -> list[float]:
    """Heights of the bars `_bar` drew in `fill`: baseline y (M) minus data-end y (first Q)."""
    pattern = r'<path d="M[\d.]+,([\d.]+) V[\d.]+ Q[\d.]+,([\d.]+) [^"]*" fill="' + fill + '"'
    return [float(base) - float(end) for base, end in re.findall(pattern, svg)]


def test_ablation_bars_start_at_zero() -> None:
    """A bar's length is its value: 40% is half as long as 80%, so nothing is cut off."""
    svg = charts.ablation_svg([("adversarial", [("S1", 4_000), ("S1+S2", 8_000)], 8_500)], "")
    (s1,) = _bar_heights(svg, charts.SERIES[0])
    (s2,) = _bar_heights(svg, charts.SERIES[1])
    assert s1 > 0
    assert s2 == pytest.approx(2 * s1, abs=0.2)


def _sweep_point(knob: str, level: int, rate: int) -> experiments.SweepPoint:
    fields: tuple[str, ...] = experiments._SWEEP_FIELDS  # pyright: ignore[reportPrivateUsage]
    summary: dict[str, int] = dict.fromkeys(fields, 0)
    summary |= {"match_rate_bps": rate, "ceiling_bps": rate, "precision_bps": 10_000}
    summary |= {"min_precision_bps": 10_000, "datasets": 1}
    return experiments.SweepPoint(
        knob=knob, level_pct=level, value=str(experiments.knob_value(knob, level)), summary=summary
    )


def _sweep(levels: tuple[int, ...]) -> experiments.SweepReport:
    return experiments.SweepReport(
        generated_at="now",
        versions={},
        machine={},
        base="realistic",
        top="adversarial",
        seeds=(0, 1, 5),
        n_orders=10,
        levels_pct=levels,
        points=tuple(_sweep_point("date_lag_days", lv, 9_000 - lv) for lv in levels),
    )


def test_sweep_chart_places_points_by_level() -> None:
    """Levels 0, 1 and 100: the 1% point sits next to 0%, not halfway across the panel."""
    svg = charts.sweep_svg(_sweep((0, 1, 100)))
    line = re.search(r'<polyline points="([^"]+)"[^>]*stroke="' + charts.SERIES[0], svg)
    assert line is not None
    xs = [float(pair.split(",")[0]) for pair in line.group(1).split()]
    assert xs[1] - xs[0] < (xs[2] - xs[0]) / 50
    assert "Seeds 0, 1, 5" in svg


def test_sweep_report_names_the_levels_it_measured() -> None:
    text = experiments.render_sweep(_sweep((25, 75)))
    assert "from 25% to 75% of its `adversarial` value" in text
    assert "## Change in match rate, 25% to 75%" in text
    assert "seeds 0, 1, 5 (3 datasets" in text


def test_a_sweep_refuses_empty_inputs(tmp_path: Path) -> None:
    """An empty pool scores as a perfect run, so it must never produce a report."""
    for seeds, knobs, levels in (([], ["tie_rate"], [0]), ([1], [], [0]), ([1], ["tie_rate"], [])):
        with pytest.raises(ValueError, match="at least one"):
            experiments.run_sweep(seeds, 20, "now", knobs, levels)
    with pytest.raises(SystemExit):
        main(["sweep", "--knobs", ",", "--seeds", "1", "--n", "20", "--out", str(tmp_path)])
    assert not list(tmp_path.iterdir())


def test_scale_throughput_is_the_median_of_each_repeats_total(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Repeats of (10, 100), (50, 50) and (100, 10) ms: the median total is 110 ms, while the
    medians added up give 100 ms."""
    real = run_dataset("realistic", 5, 40)
    timings = iter([(10, 100), (50, 50), (100, 10)])

    def fake(preset: str, seed: int, n: int) -> object:
        ingest, match = next(timings)
        return real.model_copy(update={"ingest_ms": ingest, "match_ms": match})

    monkeypatch.setattr(experiments, "run_dataset", fake)
    point = experiments.scale_point("realistic", 5, 80, 3)
    assert point.elapsed_ms == 110
    assert point.records_per_second == real.records * 1000 // 110


def test_scale_chart_and_report_describe_what_was_run() -> None:
    zero = experiments.ScalePoint(
        target_records=200,
        n_orders=91,
        records=200,
        repeats=1,
        generate_ms=0,
        ingest_ms=0,
        stage_ms={},
        match_ms=0,
        elapsed_ms=0,
        records_per_second=0,
        match_rate_bps=0,
        precision_bps=0,
    )
    report = experiments.ScaleReport(
        generated_at="now", versions={}, machine={}, preset="realistic", seed=1, points=(zero,)
    )
    svg = charts.scale_svg(report)
    assert _bar_heights(svg, charts.SERIES[0]) == []  # zero is no bar, not a full-height one
    assert "Throughput at 200 records" in svg
    assert "sized for about 200 records" in experiments.render_scale(report)
    assert experiments.records_label(100_000) == "100k"
    assert experiments.records_label(2_500) == "2,500"


@pytest.mark.parametrize(
    ("seeds", "label"),
    [
        ((100, 101, 102), "100–102"),
        ((0, 1, 5), "0, 1, 5"),
        ((7,), "7"),
        ((3, 2), "3, 2"),
        ((), "none"),
    ],
)
def test_seed_label_abbreviates_only_contiguous_runs(seeds: tuple[int, ...], label: str) -> None:
    assert seed_label(seeds) == label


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
    easy = next(p for p in h.presets if p.preset == "easy")
    assert easy.agent_false_accept_rate_bps is None
    assert "n/a (0 auto-resolutions)" in block


def test_headline_refuses_reports_that_dont_pair_run_for_run(
    reports: tuple[Report, Report],
) -> None:
    plain, with_agent = reports
    missing = with_agent.model_copy(update={"runs": with_agent.runs[1:]})
    with pytest.raises(ValueError, match="exactly one run per preset and seed"):
        headline.build_headline(plain, missing)
    doubled = with_agent.model_copy(update={"runs": (*with_agent.runs[1:], with_agent.runs[1])})
    with pytest.raises(ValueError, match="exactly one run per preset and seed"):
        headline.build_headline(plain, doubled)
    with pytest.raises(ValueError, match="matcher configs"):
        headline.build_headline(plain, with_agent.model_copy(update={"match_config_hash": "x"}))
    swapped = (with_agent.runs[0].model_copy(update={"run_id": "run_other"}), *with_agent.runs[1:])
    with pytest.raises(ValueError, match="same dataset and matcher run"):
        headline.build_headline(plain, with_agent.model_copy(update={"runs": swapped}))


def test_headline_money_must_be_whole_paise() -> None:
    summary = (ROOT / "docs" / "results" / "headline.json").read_text(encoding="utf-8")
    h = headline.Headline.model_validate_json(summary)
    first = h.presets[0]
    bad = summary.replace(
        f'"value_matched": {first.value_matched},', f'"value_matched": {first.value_matched}.0,', 1
    )
    assert bad != summary
    with pytest.raises(ValidationError):
        headline.Headline.model_validate_json(bad)


def test_headline_writes_nothing_when_the_readme_has_no_markers(
    tmp_path: Path, reports: tuple[Report, Report]
) -> None:
    plain, with_agent = reports
    write_report(plain, tmp_path / "m")
    write_report(with_agent, tmp_path / "a")
    readme = tmp_path / "README.md"
    readme.write_text(f"intro\n{headline.START}\nno end marker\n", encoding="utf-8")
    summary = tmp_path / "headline.json"
    with pytest.raises(SystemExit):
        main(
            [
                "headline",
                "--matcher",
                str(tmp_path / "m" / "report.json"),
                "--agent",
                str(tmp_path / "a" / "report.json"),
                "--summary",
                str(summary),
                "--readme",
                str(readme),
            ]
        )
    assert not summary.exists()


def test_readme_results_match_the_committed_summary() -> None:
    """Phase 9's acceptance criterion: the README's numbers are the latest report's."""
    summary = ROOT / "docs" / "results" / "headline.json"
    h = headline.Headline.model_validate_json(summary.read_text(encoding="utf-8"))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert headline.current_block(readme) == headline.render_results(h)


def _headline_rows(report_md: str, section: str) -> dict[str, list[str]]:
    """The cells of a committed report's table under `## {section}`, keyed by preset."""
    body = report_md.split(f"## {section}\n", 1)[1].split("\n## ", 1)[0]
    rows: dict[str, list[str]] = {}
    for line in body.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("| ") and cells[0] in PRESETS:
            rows[cells[0]] = cells
    return rows


def test_committed_summary_matches_the_committed_reports() -> None:
    """The summary's numbers are the ones in the two reports it names, not just self-consistent."""
    results = ROOT / "docs" / "results"
    h = headline.Headline.model_validate_json((results / "headline.json").read_text("utf-8"))
    matcher_md = (results / "final-heldout-matcher.md").read_text(encoding="utf-8")
    agent_md = (results / "final-heldout.md").read_text(encoding="utf-8")
    assert matcher_md.startswith(f"# Concord eval report `{h.matcher_report_id}`")
    assert agent_md.startswith(f"# Concord eval report `{h.agent_report_id}`")
    plain = _headline_rows(matcher_md, "Headline")
    agent = _headline_rows(agent_md, "Headline")
    agent_table = _headline_rows(agent_md, "Agent")
    assert [p.preset for p in h.presets] == list(plain)
    for p in h.presets:
        m, a, t = plain[p.preset], agent[p.preset], agent_table[p.preset]
        assert m[1].startswith(format_bps(p.precision_bps) + " ")
        assert m[3].startswith(format_bps(p.match_rate_bps) + " ")
        assert m[4] == format_bps(p.ceiling_bps)
        assert (m[5], m[6]) == (str(p.wrong), str(p.unsafe))
        assert m[9] == f"{p.exceptions_per_1000:,}"
        assert m[10] == f"{p.records_per_second:,}"
        assert a[1].startswith(format_bps(p.agent_precision_bps) + " ")
        assert a[3].startswith(format_bps(p.agent_match_rate_bps) + " ")
        assert t[3] == f"{p.agent_auto_resolved:,}"
        assert t[4].startswith(f"{p.agent_false_accepts:,} (")
