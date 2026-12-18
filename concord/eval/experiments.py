"""The noise sweep and the scale run: experiments 2 and 3 of docs/EVAL.md.

**Noise sweep.** One noise knob at a time goes from 0 to its `adversarial` value in steps,
with every other setting at `realistic`, and each point is scored over the same seeds. A point
pools its seeds the way the eval report pools a preset (counts summed, then divided), so a
sweep point and a preset row mean the same thing.

**Scale.** One preset is generated at sizes chosen to give about 1k, 10k and 100k records and
matched `repeats` times each. Only the timings vary between repeats (the data and result are
the same), so each timing is the median of its repeats. Per-stage times are the ablation's
cumulative ones: S1, then S1+S2, then S1+S2+S3.
"""

from collections.abc import Callable, Sequence
from statistics import median

from pydantic import BaseModel, ConfigDict

from concord.eval.report import preset_summary, seed_label
from concord.eval.runner import DatasetRun, machine, run_dataset, versions
from concord.eval.score import format_bps
from concord.synth import SynthConfig, preset_config
from concord.synth.config import PRESETS, NoiseConfig

SWEEP_BASE = "realistic"
SWEEP_TOP = "adversarial"
SWEEP_LEVELS_PCT: tuple[int, ...] = (0, 25, 50, 75, 100)
"""Sweep points, as a percentage of the knob's `adversarial` value."""

SCALE_TARGETS: tuple[int, ...] = (1_000, 10_000, 100_000)
"""Records to aim for. The generator is sized in orders, so the actual counts differ a little."""
RECORDS_PER_ORDER_X100 = 219
"""A `realistic` order makes about 2.19 records (ledger, recon and bank lines together)."""

_SWEEP_FIELDS = (
    "datasets",
    "records",
    "match_rate_bps",
    "min_match_rate_bps",
    "ceiling_bps",
    "precision_bps",
    "min_precision_bps",
    "wrong",
    "unsafe",
    "exceptions_per_1000",
)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def sweep_knobs() -> tuple[str, ...]:
    """Every noise knob the `adversarial` preset turns on, in NoiseConfig's order."""
    top = PRESETS[SWEEP_TOP].noise
    return tuple(name for name in NoiseConfig.model_fields if getattr(top, name))


def knob_value(knob: str, level_pct: int) -> float | int:
    """The knob's value at `level_pct` percent of its `adversarial` value. Whole-day knobs round
    down; rates are rounded to 4 places so labels stay readable."""
    if knob not in NoiseConfig.model_fields:
        raise ValueError(f"unknown noise knob {knob!r}")
    if not 0 <= level_pct <= 100:
        raise ValueError("level_pct must be 0 to 100")
    top = getattr(PRESETS[SWEEP_TOP].noise, knob)
    if isinstance(top, int):
        return top * level_pct // 100
    return round(top * level_pct / 100, 4)


def sweep_config(knob: str, level_pct: int, n: int) -> SynthConfig:
    """`realistic` with one knob set to `level_pct` percent of its `adversarial` value."""
    base = preset_config(SWEEP_BASE, n)
    value = knob_value(knob, level_pct)
    noise = NoiseConfig.model_validate({**base.noise.model_dump(), knob: value})
    return SynthConfig.model_validate(
        {
            **base.model_dump(),
            "preset": f"{SWEEP_BASE}+{knob}@{level_pct}%",
            "noise": noise.model_dump(),
        }
    )


class SweepPoint(_Frozen):
    knob: str
    level_pct: int
    value: str
    summary: dict[str, int]
    """Pooled over the seeds, as the eval report pools a preset (see `preset_summary`)."""


class SweepReport(_Frozen):
    generated_at: str
    versions: dict[str, str]
    machine: dict[str, str]
    base: str
    top: str
    seeds: tuple[int, ...]
    n_orders: int
    levels_pct: tuple[int, ...]
    points: tuple[SweepPoint, ...]

    def knobs(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(p.knob for p in self.points))

    def series(self, knob: str) -> tuple[SweepPoint, ...]:
        return tuple(p for p in self.points if p.knob == knob)


def run_sweep(
    seeds: Sequence[int],
    n: int,
    generated_at: str,
    knobs: Sequence[str] | None = None,
    levels_pct: Sequence[int] = SWEEP_LEVELS_PCT,
    progress: Callable[[SweepPoint], None] | None = None,
) -> SweepReport:
    chosen = tuple(knobs) if knobs is not None else sweep_knobs()
    levels = tuple(sorted(set(levels_pct)))
    if not seeds or not chosen or not levels:
        # An empty pool scores as a perfect run (0 of 0 is 100%), so refuse it.
        raise ValueError("a sweep needs at least one seed, knob and level")
    points: list[SweepPoint] = []
    for knob in chosen:
        for level in levels:
            synth = sweep_config(knob, level, n)
            runs = [
                run_dataset(synth.preset, seed, n, synth=synth, ablation=False) for seed in seeds
            ]
            full = preset_summary(runs)
            point = SweepPoint(
                knob=knob,
                level_pct=level,
                value=str(knob_value(knob, level)),
                summary={k: full[k] for k in _SWEEP_FIELDS},
            )
            points.append(point)
            if progress is not None:
                progress(point)
    return SweepReport(
        generated_at=generated_at,
        versions=versions(),
        machine=machine(),
        base=SWEEP_BASE,
        top=SWEEP_TOP,
        seeds=tuple(seeds),
        n_orders=n,
        levels_pct=levels,
        points=tuple(points),
    )


def orders_for(records: int) -> int:
    """Orders that give about `records` records on `realistic`."""
    return max(1, records * 100 // RECORDS_PER_ORDER_X100)


class ScalePoint(_Frozen):
    target_records: int
    n_orders: int
    records: int
    repeats: int
    generate_ms: int
    ingest_ms: int
    stage_ms: dict[str, int]
    """Cumulative matcher time per ablation step (`S1`, `S1+S2`, `S1+S2+S3`), median."""
    match_ms: int
    elapsed_ms: int
    """End to end (ingest plus the full match): the median over repeats of each repeat's sum."""
    records_per_second: int
    """`records` over `elapsed_ms`."""
    match_rate_bps: int
    precision_bps: int


class ScaleReport(_Frozen):
    generated_at: str
    versions: dict[str, str]
    machine: dict[str, str]
    preset: str
    seed: int
    points: tuple[ScalePoint, ...]

    def sizes(self) -> str:
        """The sizes aimed at, as `1k, 10k and 100k`."""
        return _and([records_label(p.target_records) for p in self.points])


def records_label(n: int) -> str:
    """`1000` -> `1k`; sizes that aren't whole thousands keep their digits."""
    return f"{n // 1000:,}k" if n >= 1000 and n % 1000 == 0 else f"{n:,}"


def _and(items: Sequence[str]) -> str:
    if not items:
        return "no"
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _median_ms(values: Sequence[int]) -> int:
    return int(median(values))


def scale_point(preset: str, seed: int, target: int, repeats: int) -> ScalePoint:
    if repeats < 1:
        raise ValueError("repeats must be at least 1")
    n = orders_for(target)
    runs: list[DatasetRun] = [run_dataset(preset, seed, n) for _ in range(repeats)]
    first = runs[0]
    ingest_ms = _median_ms([r.ingest_ms for r in runs])
    match_ms = _median_ms([r.match_ms for r in runs])
    # The median of the sums, not the sum of the medians: they differ when one repeat has a
    # slow read and another a slow match.
    elapsed = _median_ms([r.ingest_ms + r.match_ms for r in runs])
    return ScalePoint(
        target_records=target,
        n_orders=n,
        records=first.records,
        repeats=repeats,
        generate_ms=_median_ms([r.generate_ms for r in runs]),
        ingest_ms=ingest_ms,
        stage_ms={
            step.stages: _median_ms([r.ablation[i].match_ms for r in runs])
            for i, step in enumerate(first.ablation)
        },
        match_ms=match_ms,
        elapsed_ms=elapsed,
        records_per_second=0 if elapsed == 0 else first.records * 1000 // elapsed,
        match_rate_bps=first.metrics.match_rate_bps,
        precision_bps=first.metrics.precision_bps,
    )


def run_scale(
    preset: str,
    seed: int,
    generated_at: str,
    targets: Sequence[int] = SCALE_TARGETS,
    repeats: int = 3,
    progress: Callable[[ScalePoint], None] | None = None,
) -> ScaleReport:
    if not targets:
        raise ValueError("a scale run needs at least one size")
    points: list[ScalePoint] = []
    for target in targets:
        point = scale_point(preset, seed, target, repeats)
        points.append(point)
        if progress is not None:
            progress(point)
    return ScaleReport(
        generated_at=generated_at,
        versions=versions(),
        machine=machine(),
        preset=preset,
        seed=seed,
        points=tuple(points),
    )


def _header(versions_: dict[str, str], machine_: dict[str, str], generated_at: str) -> list[str]:
    vers = ", ".join(f"{k} {v}" for k, v in versions_.items())
    mach = ", ".join(f"{k}: {v}" for k, v in machine_.items())
    return [f"- Generated: {generated_at}", f"- Versions: {vers}", f"- Machine: {mach}"]


def render_sweep(report: SweepReport) -> str:
    seeds = seed_label(report.seeds)
    lo, hi = level_range(report)
    datasets = "dataset" if len(report.seeds) == 1 else "datasets"
    lines = [
        "# Noise sweep",
        "",
        f"One noise knob at a time, from {lo}% to {hi}% of its `{report.top}` value; every other "
        f"setting at `{report.base}`. Each point pools seeds {seeds} "
        f"({len(report.seeds)} {datasets} of {report.n_orders:,} orders). Deterministic stages "
        "only. The ceiling is the share of records that truly belong to a match, so a knob that "
        "creates real exceptions lowers it along with the match rate.",
        "",
        *_header(report.versions, report.machine, report.generated_at),
        "",
        "| Knob | Level | Value | Match rate | Ceiling | Precision | Worst-seed precision "
        "| Wrong | Unsafe |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for p in report.points:
        s = p.summary
        lines.append(
            f"| `{p.knob}` | {p.level_pct}% | {p.value} | {format_bps(s['match_rate_bps'])} "
            f"| {format_bps(s['ceiling_bps'])} | {format_bps(s['precision_bps'])} "
            f"| {format_bps(s['min_precision_bps'])} | {s['wrong']} | {s['unsafe']} |"
        )
    lines += ["", f"## Change in match rate, {lo}% to {hi}% of the `{report.top}` value", ""]
    drops: list[tuple[int, str, SweepPoint, SweepPoint]] = []
    for knob in report.knobs():
        series = report.series(knob)
        drop = series[0].summary["match_rate_bps"] - series[-1].summary["match_rate_bps"]
        drops.append((drop, knob, series[0], series[-1]))
    for drop, knob, low, high in sorted(drops, key=lambda d: (-d[0], d[1])):
        lines.append(
            f"- `{knob}` from {low.value} to {high.value}: match rate "
            f"{format_bps(low.summary['match_rate_bps'])} → "
            f"{format_bps(high.summary['match_rate_bps'])} ({-drop / 100:+.2f} pp), ceiling "
            f"{format_bps(low.summary['ceiling_bps'])} → {format_bps(high.summary['ceiling_bps'])}"
        )
    return "\n".join(lines) + "\n"


def level_range(report: SweepReport) -> tuple[int, int]:
    levels = report.levels_pct or (0,)
    return min(levels), max(levels)


def render_scale(report: ScaleReport) -> str:
    lines = [
        "# Scale",
        "",
        f"`{report.preset}`, seed {report.seed}, sized for about {report.sizes()} records. "
        "Timings are medians of the repeats; the data and results don't change between them. "
        "Records per second is end to end: reading the three files plus the full match, the "
        "median over repeats of each repeat's total.",
        "",
        *_header(report.versions, report.machine, report.generated_at),
        "",
        "| Records | Orders | Repeats | Ingest | S1 | S1+S2 | S1+S2+S3 | Records / s "
        "| Match rate | Precision |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for p in report.points:
        stages = " | ".join(f"{p.stage_ms.get(s, 0):,} ms" for s in ("S1", "S1+S2", "S1+S2+S3"))
        lines.append(
            f"| {p.records:,} | {p.n_orders:,} | {p.repeats} | {p.ingest_ms:,} ms | {stages} "
            f"| {p.records_per_second:,} | {format_bps(p.match_rate_bps)} "
            f"| {format_bps(p.precision_bps)} |"
        )
    return "\n".join(lines) + "\n"
