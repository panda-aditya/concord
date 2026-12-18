"""Static SVG charts for the README and the pitch: the ablation, the noise sweep and the scale run.

They are pictures for a page and a video, so they're light-mode only, with no interaction:
values are written on the marks or at line ends, and the markdown reports beside them have the
full tables. Colours follow one validated categorical order (blue, orange, aqua, yellow), with
ink and grid in neutral greys. Rates are basis points (ints) in and percentages out; only the
drawing coordinates are floats.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from html import escape

from concord.eval.experiments import ScaleReport, SweepReport, level_range
from concord.eval.report import Report, by_preset, seed_label
from concord.eval.runner import ABLATION, AGENT_STEP
from concord.eval.score import bps

SERIES = ("#257de0", "#f47230", "#00b894", "#f2a600")
"""Categorical slots 1–4, in this order (adjacent pairs are colour-blind safe)."""
SURFACE = "#ffffff"
INK = "#191919"
INK_2 = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'

STEP_LABELS = {"S1": "S1 exact keys", "S1+S2": "+ S2 rules", "S1+S2+S3": "+ S3 subset-sum"}
STEP_LABELS[AGENT_STEP] = "+ agent"


def pct(value_bps: int, places: int = 1) -> str:
    """Basis points as a percentage string, rounded half up: 9123 -> '91.2%'."""
    scale = 10 ** (2 - places)
    rounded = (value_bps + scale // 2) // scale
    whole, frac = divmod(rounded, 10**places)
    return f"{whole}.{frac:0{places}d}%" if places else f"{whole}%"


def _num(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".")


@dataclass
class _Svg:
    width: int
    height: int
    title: str
    parts: list[str]

    def text(
        self,
        x: float,
        y: float,
        content: str,
        *,
        size: int = 12,
        fill: str = INK_2,
        anchor: str = "start",
        weight: int = 400,
    ) -> None:
        self.parts.append(
            f'<text x="{_num(x)}" y="{_num(y)}" font-size="{size}" fill="{fill}" '
            f'text-anchor="{anchor}" font-weight="{weight}">{escape(content)}</text>'
        )

    def line(
        self, x1: float, y1: float, x2: float, y2: float, stroke: str, width: float = 1
    ) -> None:
        self.parts.append(
            f'<line x1="{_num(x1)}" y1="{_num(y1)}" x2="{_num(x2)}" y2="{_num(y2)}" '
            f'stroke="{stroke}" stroke-width="{_num(width)}"/>'
        )

    def render(self) -> str:
        head = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.width} {self.height}" '
            f'width="{self.width}" height="{self.height}" role="img" font-family=\'{FONT}\'>'
            f"<title>{escape(self.title)}</title>"
            f'<rect width="{self.width}" height="{self.height}" fill="{SURFACE}"/>'
        )
        return head + "".join(self.parts) + "</svg>\n"


def _bar(x: float, y: float, w: float, h: float, fill: str) -> str:
    """A bar anchored at its baseline (bottom), with only the data end rounded (4px)."""
    r = min(4.0, w / 2, h)
    if h <= 0:
        return ""
    return (
        f'<path d="M{_num(x)},{_num(y + h)} V{_num(y + r)} Q{_num(x)},{_num(y)} {_num(x + r)},'
        f"{_num(y)} H{_num(x + w - r)} Q{_num(x + w)},{_num(y)} {_num(x + w)},{_num(y + r)} "
        f'V{_num(y + h)} Z" fill="{fill}"/>'
    )


def ablation_rows(report: Report) -> list[tuple[str, list[tuple[str, int]], int]]:
    """Per preset: (preset, [(step, pooled match rate bps)], pooled ceiling bps)."""
    rows: list[tuple[str, list[tuple[str, int]], int]] = []
    for preset, runs in by_preset(report).items():
        records = sum(r.records for r in runs)
        names = [name for name, _ in ABLATION]
        if all(len(r.ablation) > len(ABLATION) for r in runs):
            names.append(AGENT_STEP)
        steps = [
            (name, bps(sum(r.ablation[i].records_matched for r in runs), records))
            for i, name in enumerate(names)
        ]
        ceiling = bps(
            sum(r.metrics.loops[0].records_in_true_matches for r in runs)
            + sum(r.metrics.loops[1].records_in_true_matches for r in runs),
            records,
        )
        rows.append((preset, steps, ceiling))
    return rows


def ablation_svg(rows: Sequence[tuple[str, Sequence[tuple[str, int]], int]], subtitle: str) -> str:
    """Grouped bars: one group per preset, one bar per pipeline step, ceiling as a tick."""
    steps = [name for name, _ in rows[0][1]] if rows else []
    group_w, bar_w, gap = 168, 30, 2
    left, top, plot_h = 56, 96, 260
    width = left + group_w * len(rows) + 24
    height = top + plot_h + 64
    svg = _Svg(width, height, "Match rate by pipeline step and preset", [])
    svg.text(left - 40, 30, "What each layer adds", size=17, fill=INK, weight=600)
    svg.text(left - 40, 52, subtitle, size=12)
    # Legend, one swatch per step, in bar order.
    lx = left - 40
    for i, name in enumerate(steps):
        svg.parts.append(
            f'<rect x="{lx}" y="66" width="10" height="10" rx="2" fill="{SERIES[i]}"/>'
        )
        label = STEP_LABELS.get(name, name)
        svg.text(lx + 15, 75, label, size=12)
        lx += 24 + 7 * len(label)

    def y(value: int) -> float:
        return top + plot_h * (10_000 - value) / 10_000

    for tick in range(0, 10_001, 2_000):
        svg.line(left, y(tick), width - 16, y(tick), GRID)
        svg.text(left - 8, y(tick) + 4, pct(tick, 0), size=11, anchor="end")
    svg.line(left, top + plot_h, width - 16, top + plot_h, AXIS)
    for g, (preset, values, ceiling) in enumerate(rows):
        x0 = left + g * group_w + (group_w - len(values) * (bar_w + gap)) / 2
        for i, (_, value) in enumerate(values):
            x = x0 + i * (bar_w + gap)
            svg.parts.append(_bar(x, y(value), bar_w, top + plot_h - y(value), SERIES[i]))
        last_x = x0 + (len(values) - 1) * (bar_w + gap)
        final = values[-1][1]
        label_y = min(y(final), y(ceiling)) - 6
        svg.text(last_x + bar_w / 2, label_y, pct(final), size=11, fill=INK, anchor="middle")
        cx1, cx2 = x0 - 4, x0 + len(values) * (bar_w + gap) + 2
        svg.parts.append(
            f'<line x1="{_num(cx1)}" y1="{_num(y(ceiling))}" x2="{_num(cx2)}" '
            f'y2="{_num(y(ceiling))}" stroke="{INK}" stroke-width="1.5" stroke-dasharray="4 3"/>'
        )
        svg.text(
            x0 + len(values) * (bar_w + gap) / 2,
            top + plot_h + 20,
            preset,
            size=12,
            fill=INK,
            anchor="middle",
        )
        svg.text(
            x0 + len(values) * (bar_w + gap) / 2,
            top + plot_h + 36,
            f"S1 {pct(values[0][1])}",
            size=11,
            anchor="middle",
        )
    svg.text(
        left,
        height - 10,
        "Dashed line: ceiling, the share of records that truly belong "
        "to a match. The rest are real exceptions.",
        size=11,
    )
    return svg.render()


def sweep_svg(report: SweepReport) -> str:
    """Small multiples, one panel per knob: match rate (blue) and ceiling (grey, dashed) as the
    knob goes from 0 to its adversarial value. All panels share one y scale."""
    knobs = report.knobs()
    cols = 5
    rows_n = -(-len(knobs) // cols)
    pw, ph, gx, gy = 168, 112, 28, 72
    left, top = 44, 104
    width = left + cols * (pw + gx)
    height = top + rows_n * (ph + gy) + 20
    values = [p.summary[k] for p in report.points for k in ("match_rate_bps", "ceiling_bps")]
    low = (min(values, default=0) // 500) * 500
    high = min(10_000, -(-max(values, default=10_000) // 500) * 500)
    if high <= low:
        high = low + 500
    svg = _Svg(width, height, "Noise sweep: match rate as each noise knob rises", [])
    svg.text(
        16,
        28,
        "Noise sweep: one knob at a time, realistic → adversarial",
        size=17,
        fill=INK,
        weight=600,
    )
    lo, hi = level_range(report)
    svg.text(
        16,
        50,
        f"Match rate (blue) and ceiling (grey, dashed); every other setting at "
        f"{report.base}. Seeds {seed_label(report.seeds)}, {report.n_orders:,} orders each.",
        size=12,
    )
    svg.text(
        16,
        68,
        f"Each panel's x axis runs from {lo}% to {hi}% of the knob's {report.top} value; "
        "the values under it are the knob's settings at the two ends.",
        size=12,
    )
    for k, knob in enumerate(knobs):
        cx = left + (k % cols) * (pw + gx)
        cy = top + (k // cols) * (ph + gy)
        series = report.series(knob)

        def px(level: int, cx: float = cx) -> float:
            # By level, not by position: uneven levels keep their spacing.
            return cx + pw * (level - lo) / max(hi - lo, 1)

        def py(v: int, cy: float = cy) -> float:
            return cy + ph * (high - v) / (high - low)

        for tick in range(low, high + 1, 500):
            svg.line(cx, py(tick), cx + pw, py(tick), GRID)
            if k % cols == 0:
                svg.text(cx - 6, py(tick) + 4, pct(tick, 0), size=10, anchor="end")
        svg.line(cx, cy + ph, cx + pw, cy + ph, AXIS)
        svg.text(cx, cy - 10, knob, size=12, fill=INK, weight=600)
        ceiling = " ".join(
            f"{_num(px(p.level_pct))},{_num(py(p.summary['ceiling_bps']))}" for p in series
        )
        svg.parts.append(
            f'<polyline points="{ceiling}" fill="none" stroke="{INK_2}" stroke-width="1.5" '
            'stroke-dasharray="4 3"/>'
        )
        rate = " ".join(
            f"{_num(px(p.level_pct))},{_num(py(p.summary['match_rate_bps']))}" for p in series
        )
        svg.parts.append(
            f'<polyline points="{rate}" fill="none" stroke="{SERIES[0]}" stroke-width="2" '
            'stroke-linejoin="round" stroke-linecap="round"/>'
        )
        first, last = series[0], series[-1]
        svg.text(cx, cy + ph + 15, first.value, size=10, anchor="start")
        svg.text(cx + pw, cy + ph + 15, last.value, size=10, anchor="end")
        start, end = first.summary["match_rate_bps"], last.summary["match_rate_bps"]
        svg.text(cx, cy + ph + 30, f"match rate {pct(start)} → {pct(end)}", size=10, fill=INK)
        worst = min(p.summary["min_precision_bps"] for p in series)
        svg.text(cx, cy + ph + 44, f"worst precision {pct(worst, 2)}", size=10)
    return svg.render()


def scale_svg(report: ScaleReport) -> str:
    """Bars: end-to-end records per second at each size, with the wall time on each bar."""
    points = report.points
    left, top, plot_h, bar_w, gap = 64, 80, 220, 96, 56
    width = left + len(points) * (bar_w + gap) + 24
    height = top + plot_h + 70
    peak = max((p.records_per_second for p in points), default=1)
    step = 2_000
    high = max(step, -(-peak // step) * step)  # one tick at least, so zero sits at zero

    def y(v: int) -> float:
        return top + plot_h * (high - v) / max(high, 1)

    svg = _Svg(width, height, f"Throughput at {report.sizes()} records", [])
    svg.text(16, 28, "Throughput by dataset size", size=17, fill=INK, weight=600)
    svg.text(
        16,
        50,
        f"Records per second, end to end (read three files, run S1–S3); "
        f"{report.preset}, median of repeats.",
        size=12,
    )
    for tick in range(0, high + 1, step):
        svg.line(left, y(tick), width - 16, y(tick), GRID)
        svg.text(left - 8, y(tick) + 4, f"{tick:,}", size=11, anchor="end")
    svg.line(left, top + plot_h, width - 16, top + plot_h, AXIS)
    for i, p in enumerate(points):
        x = left + gap / 2 + i * (bar_w + gap)
        svg.parts.append(
            _bar(
                x, y(p.records_per_second), bar_w, top + plot_h - y(p.records_per_second), SERIES[0]
            )
        )
        svg.text(
            x + bar_w / 2,
            y(p.records_per_second) - 8,
            f"{p.records_per_second:,}/s",
            size=12,
            fill=INK,
            anchor="middle",
        )
        seconds = (p.elapsed_ms + 50) // 100
        svg.text(
            x + bar_w / 2,
            top + plot_h + 20,
            f"{p.records:,} records",
            size=12,
            fill=INK,
            anchor="middle",
        )
        svg.text(
            x + bar_w / 2,
            top + plot_h + 36,
            f"{seconds // 10}.{seconds % 10} s",
            size=11,
            anchor="middle",
        )
    return svg.render()
