"""The CI regression gate (docs/EVAL.md): a small fixed eval compared with a committed baseline.

The CI eval is `realistic`, seeds 0–2, 500 orders each, deterministic stages only. It takes a few
seconds and gives the same numbers on every machine, so any change is a real change. The check
fails if pooled precision or pooled match rate falls more than `TOLERANCE_BPS` (1 percentage
point) below the baseline. A rise, or a fall within tolerance, passes and is reported, so the
baseline can be refreshed on purpose with `concord eval-baseline --update`.
"""

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from concord.eval.runner import DatasetRun, run_all, versions
from concord.eval.score import bps, format_bps

PRESET = "realistic"
SEEDS = (0, 1, 2)
N_ORDERS = 500
TOLERANCE_BPS = 100
GATED = ("precision_bps", "match_rate_bps")
"""Metrics a fall in which fails the build. Recall is reported but not gated."""


class BaselineSeed(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    seed: int
    precision_bps: int
    recall_bps: int
    match_rate_bps: int


class Baseline(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    preset: str
    n_orders: int
    versions: dict[str, str]
    precision_bps: int
    recall_bps: int
    match_rate_bps: int
    seeds: tuple[BaselineSeed, ...]


def measure() -> Baseline:
    runs = run_all([PRESET], SEEDS, N_ORDERS)
    return baseline_from(runs)


def baseline_from(runs: list[DatasetRun]) -> Baseline:
    def total(field: str) -> int:
        return sum(int(getattr(lp, field)) for r in runs for lp in r.metrics.loops)

    return Baseline(
        preset=PRESET,
        n_orders=N_ORDERS,
        versions=versions(),
        precision_bps=bps(total("correct"), total("accepted")),
        recall_bps=bps(total("correct"), total("true_matches")),
        match_rate_bps=bps(total("records_matched"), total("records")),
        seeds=tuple(
            BaselineSeed(
                seed=r.seed,
                precision_bps=r.metrics.precision_bps,
                recall_bps=r.metrics.recall_bps,
                match_rate_bps=r.metrics.match_rate_bps,
            )
            for r in runs
        ),
    )


def load(path: Path) -> Baseline:
    return Baseline.model_validate_json(path.read_text(encoding="utf-8"))


def save(baseline: Baseline, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(baseline.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def compare(current: Baseline, committed: Baseline) -> tuple[bool, list[str]]:
    """Whether `current` passes against `committed`, and a line per metric saying why."""
    ok = True
    lines: list[str] = []
    if (current.preset, current.n_orders) != (committed.preset, committed.n_orders):
        return False, [
            f"baseline is for {committed.preset} n={committed.n_orders}, "
            f"but the CI eval is {current.preset} n={current.n_orders}"
        ]
    if [s.seed for s in current.seeds] != [s.seed for s in committed.seeds]:
        return False, ["baseline seeds differ from the CI eval's seeds"]
    for field in ("precision_bps", "recall_bps", "match_rate_bps"):
        now = int(getattr(current, field))
        then = int(getattr(committed, field))
        change = now - then
        name = field.removesuffix("_bps").replace("_", " ")
        verdict = "ok"
        if field in GATED and change < -TOLERANCE_BPS:
            verdict = "FAIL: fell more than 1 percentage point"
            ok = False
        elif change < 0:
            verdict = "fell, within tolerance" if field in GATED else "fell (not gated)"
        elif change > 0:
            verdict = "rose"
        sign = "+" if change >= 0 else "-"
        points = f"{sign}{abs(change) // 100}.{abs(change) % 100:02d} pp"
        lines.append(
            f"{name}: {format_bps(now)} vs baseline {format_bps(then)} ({points}) {verdict}"
        )
    if current.versions != committed.versions:
        lines.append(f"versions changed: {committed.versions} -> {current.versions}")
    return ok, lines
