"""Build `report.json` and `report.md` from a set of dataset runs (docs/EVAL.md, Report).

Numbers per preset are pooled over its seeds (counts summed, then divided), with the worst seed
alongside where it matters. The markdown keeps every section the report must have: header,
headline, per-loop detail, ablation, funnel, categories, per-seed results, the unresolved
exceptions and every wrong or unsafe accept. Only the unresolved table can be long; it's sorted
by ₹ at risk and cut at `max_rows`, with the cut stated and the full list in the JSON.
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from concord.eval.metrics import CategoryMetrics, LoopMetrics
from concord.eval.runner import ABLATION, AGENT_STEP, DatasetRun
from concord.eval.score import bps, format_bps
from concord.models import Loop


class Report(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    """Hash of everything that decides the numbers: presets, seeds, n, match config and code,
    matcher and generator versions. Timings and the machine don't change it."""
    generated_at: str
    versions: dict[str, str]
    match_config_hash: str
    match_config: dict[str, object]
    presets: tuple[str, ...]
    seeds: tuple[int, ...]
    n_orders: int
    machine: dict[str, str]
    runs: tuple[DatasetRun, ...]


def report_id_for(
    presets: Sequence[str],
    seeds: Sequence[int],
    n: int,
    match_config_hash: str,
    versions: dict[str, str],
) -> str:
    material = json.dumps(
        {
            "presets": list(presets),
            "seeds": list(seeds),
            "n": n,
            "config": match_config_hash,
            "versions": versions,
        },
        sort_keys=True,
    )
    return "eval_" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:12]


def rupees(paise: int) -> str:
    """`12345678` -> `₹1,23,456.78` (Indian digit grouping)."""
    sign = "-" if paise < 0 else ""
    whole, frac = divmod(abs(paise), 100)
    digits = str(whole)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join([*groups, tail])
    return f"{sign}₹{digits}.{frac:02d}"


def _pct(value: int) -> str:
    return format_bps(value)


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _loop_total(runs: Sequence[DatasetRun], loop: Loop, field: str) -> int:
    total = 0
    for run in runs:
        metrics = run.metrics.loops[0] if loop is Loop.A else run.metrics.loops[1]
        total += int(getattr(metrics, field))
    return total


def _both(runs: Sequence[DatasetRun], field: str) -> int:
    return _loop_total(runs, Loop.A, field) + _loop_total(runs, Loop.B, field)


def _pooled_loop(runs: Sequence[DatasetRun], loop: Loop) -> LoopMetrics:
    fields = LoopMetrics.model_fields
    values: dict[str, object] = {"loop": loop}
    for name in fields:
        if name != "loop":
            values[name] = _loop_total(runs, loop, name)
    return LoopMetrics.model_validate(values)


def _pooled_categories(runs: Sequence[DatasetRun]) -> list[CategoryMetrics]:
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    order: list[str] = []
    for run in runs:
        for c in run.metrics.categories:
            key = c.category.value
            if key not in totals:
                order.append(key)
            row = totals[key]
            row[0] += c.truth_records
            row[1] += c.flagged_records
            row[2] += c.correct_records
    rows = [
        CategoryMetrics.model_validate(
            {
                "category": key,
                "truth_records": totals[key][0],
                "flagged_records": totals[key][1],
                "correct_records": totals[key][2],
            }
        )
        for key in order
    ]
    return sorted(rows, key=lambda c: (-c.truth_records, c.category.value))


def by_preset(report: Report) -> dict[str, list[DatasetRun]]:
    grouped: dict[str, list[DatasetRun]] = {p: [] for p in report.presets}
    for run in report.runs:
        grouped.setdefault(run.preset, []).append(run)
    return grouped


def preset_summary(runs: Sequence[DatasetRun]) -> dict[str, int]:
    """Pooled headline numbers for one preset, as integers (bps, paise, counts)."""
    records = _both(runs, "records")
    elapsed = sum(r.ingest_ms + r.match_ms + r.agent_ms for r in runs)
    return {
        "datasets": len(runs),
        "records": records,
        "precision_bps": bps(_both(runs, "correct"), _both(runs, "accepted")),
        "min_precision_bps": min((r.metrics.precision_bps for r in runs), default=10_000),
        "recall_bps": bps(_both(runs, "correct"), _both(runs, "true_matches")),
        "match_rate_bps": bps(_both(runs, "records_matched"), records),
        "min_match_rate_bps": min((r.metrics.match_rate_bps for r in runs), default=10_000),
        "ceiling_bps": bps(_both(runs, "records_in_true_matches"), records),
        "wrong": sum(len(r.metrics.wrong_matches) for r in runs),
        "unsafe": sum(len(r.metrics.unsafe_accepts) for r in runs),
        "justified_abstentions": _loop_total(runs, Loop.B, "justified_abstentions"),
        "unchecked_accepts": _loop_total(runs, Loop.B, "unchecked_accepts"),
        "unchecked_abstentions": _loop_total(runs, Loop.B, "unchecked_abstentions"),
        "missed_true_matches": _both(runs, "true_matches") - _both(runs, "correct"),
        "exception_precision_bps": bps(
            _both(runs, "flagged_true_exceptions"), _both(runs, "flagged_records")
        ),
        "exception_recall_bps": bps(
            _both(runs, "flagged_true_exceptions"), _both(runs, "true_exception_records")
        ),
        "category_accuracy_bps": bps(
            _both(runs, "right_category"), _both(runs, "flagged_true_exceptions")
        ),
        "exceptions": _both(runs, "exceptions"),
        "needs_review": _both(runs, "needs_review"),
        "exceptions_per_1000": 0 if records == 0 else _both(runs, "exceptions") * 1000 // records,
        "value_matched": _both(runs, "value_matched"),
        "value_at_risk": _both(runs, "value_at_risk"),
        "gate_rejects": sum(r.metrics.gate_rejects for r in runs),
        "ingest_issues": sum(r.metrics.ingest_issues for r in runs),
        "records_per_second": 0 if elapsed == 0 else records * 1000 // elapsed,
        "match_ms_mean": sum(r.match_ms for r in runs) // max(len(runs), 1),
        **_agent_summary(runs),
    }


def _false_rate(summary: dict[str, int]) -> str:
    rate = summary.get("agent_false_accept_rate_bps")
    return "n/a" if rate is None else _pct(rate)


def _agent_summary(runs: Sequence[DatasetRun]) -> dict[str, int]:
    agents = [r.agent for r in runs if r.agent is not None]
    if not agents:
        return {}
    resolved = sum(a.auto_resolved for a in agents)
    false = sum(a.false_accepts for a in agents)
    asked = sum(a.asked_model for a in agents)
    steps = sum(a.turns + a.tool_calls for a in agents)
    return {
        "agent_clusters": sum(a.clusters for a in agents),
        "agent_asked_model": asked,
        "agent_auto_resolved": resolved,
        "agent_false_accepts": false,
        # Omitted when nothing was auto-resolved: 0/0 is not a rate.
        **({"agent_false_accept_rate_bps": bps(false, resolved)} if resolved else {}),
        "agent_gate_rejects": sum(a.gate_rejects for a in agents),
        "agent_declined_unique": sum(a.declined_unique for a in agents),
        "agent_needs_review": sum(a.needs_review for a in agents),
        "agent_unresolved_budget": sum(a.unresolved_budget for a in agents),
        "agent_invalid_replies": sum(a.invalid_replies for a in agents),
        "agent_mean_steps_x100": 0 if asked == 0 else steps * 100 // asked,
        "agent_llm_fresh": sum(a.llm_fresh for a in agents),
        "agent_llm_cached": sum(a.llm_cached for a in agents),
        "agent_unavailable_runs": sum(1 for a in agents if not a.available),
        "agent_ms_mean": sum(r.agent_ms for r in runs) // max(len(runs), 1),
    }


def write_report(report: Report, out: Path, max_rows: int = 200) -> tuple[Path, Path]:
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / "report.json"
    md_path = out / "report.md"
    payload = report.model_dump(mode="json")
    for run, dumped in zip(report.runs, payload["runs"], strict=True):
        dumped["summary"] = {
            "precision_bps": run.metrics.precision_bps,
            "recall_bps": run.metrics.recall_bps,
            "match_rate_bps": run.metrics.match_rate_bps,
            "ceiling_bps": run.metrics.ceiling_bps,
            "exceptions_per_1000": run.metrics.exceptions_per_1000,
            "records_per_second": run.records_per_second,
        }
    payload["presets_summary"] = {
        preset: preset_summary(runs) for preset, runs in by_preset(report).items()
    }
    json_path.write_text(
        json.dumps(payload, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    md_path.write_text(render_markdown(report, max_rows), encoding="utf-8", newline="\n")
    return md_path, json_path


def read_report(path: Path) -> Report:
    """Load a `report.json` written by `write_report`, dropping the derived summaries it adds."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload.pop("presets_summary", None)
    for run in payload.get("runs", []):
        run.pop("summary", None)
    return Report.model_validate(payload)


def seed_label(seeds: Sequence[int]) -> str:
    """`100–119` for a contiguous ascending run of two or more seeds, else `0, 1, 5`."""
    listed = list(seeds)
    if len(listed) > 1 and listed == list(range(listed[0], listed[-1] + 1)):
        return f"{listed[0]}–{listed[-1]}"
    return ", ".join(str(s) for s in listed) or "none"


def render_markdown(report: Report, max_rows: int = 200) -> str:
    groups = by_preset(report)
    summaries = {p: preset_summary(runs) for p, runs in groups.items()}
    seeds = list(report.seeds)
    contiguous = len(seeds) > 1 and seeds[0] >= 0 and seeds == list(range(seeds[0], seeds[-1] + 1))
    seed_text = seed_label(seeds)
    seed_arg = f"{seeds[0]}-{seeds[-1]}" if contiguous else ",".join(str(s) for s in seeds)
    rows_arg = "" if max_rows == 200 else f" --max-rows {max_rows}"
    lines: list[str] = []
    add = lines.append

    add(f"# Concord eval report `{report.report_id}`")
    add("")
    with_agent = any(r.agent is not None for r in report.runs)
    model = report.versions.get("model", "none")
    scope = (
        f"Deterministic stages (S1–S3), then the controller agent on what they left (model "
        f"`{model}`)."
        if with_agent
        else "Deterministic stages only (S1–S3), no agent."
    )
    add(
        f"{len(report.runs)} datasets: presets {', '.join(report.presets)} × seeds {seed_text}, "
        f"{report.n_orders:,} orders each. {scope}"
    )
    add("")
    add("| | |")
    add("|---|---|")
    add(f"| Generated | {report.generated_at} |")
    v = report.versions
    add(
        f"| Code / matcher / generator | {v.get('code', '?')} / {v.get('matcher', '?')} / "
        f"{v.get('generator', '?')} |"
    )
    add(f"| Match config hash | `{report.match_config_hash[:16]}` |")
    if with_agent:
        add(
            f"| Agent / policy / model | {v.get('agent', '?')} / `{v.get('agent_policy', '?')}` "
            f"/ `{model}` |"
        )
    m = report.machine
    add(
        "| Machine | "
        + ", ".join(
            x
            for x in (
                m.get("cpu"),
                f"{m['logical_cpus']} logical CPUs" if "logical_cpus" in m else None,
                m.get("memory"),
                m.get("os"),
                f"Python {m['python']}" if "python" in m else None,
            )
            if x
        )
        + " |"
    )
    add("")
    agent_arg = " --agent" if with_agent else ""
    add(
        "Reproduce with `uv run concord eval --presets "
        f"{','.join(report.presets)} --seeds {seed_arg} --n {report.n_orders}{rows_arg}"
        f"{agent_arg}`. Every number except timings is identical on a rerun"
        + (
            " (the agent's model replies come from the reply cache; add `--llm-replay` to "
            "refuse fresh calls)."
            if with_agent
            else "."
        )
    )
    add("")

    add("## Headline")
    add("")
    add(
        "Precision and recall are over ground-truth groups, match rate over records, all pooled "
        "across seeds; *min* is the worst seed. The ceiling is the share of records that "
        "belong to a true match; the rest are true exceptions, so a perfect run stops there."
    )
    add("")
    add(
        "| Preset | Precision (min) | Recall | Match rate (min) | Ceiling | Wrong accepts | "
        "Unsafe accepts | ₹ reconciled | ₹ in exceptions | Exceptions / 1k records | "
        "Records / s |"
    )
    add("|---|---|---|---|---|---|---|---|---|---|---|")
    for preset, s in summaries.items():
        add(
            f"| {preset} | {_pct(s['precision_bps'])} ({_pct(s['min_precision_bps'])}) | "
            f"{_pct(s['recall_bps'])} | {_pct(s['match_rate_bps'])} "
            f"({_pct(s['min_match_rate_bps'])}) | {_pct(s['ceiling_bps'])} | {s['wrong']} | "
            f"{s['unsafe']} | {rupees(s['value_matched'])} | {rupees(s['value_at_risk'])} | "
            f"{s['exceptions_per_1000']} | {s['records_per_second']:,} |"
        )
    add("")
    add(
        "Records/s is end to end (ingest plus all three stages"
        + (", plus the agent and its model calls" if with_agent else "")
        + ") on one core. ₹ reconciled is "
        "the ledger amount of Loop A matches plus the bank credits of Loop B matches; ₹ in "
        "exceptions sums each exception's amount at risk."
    )
    add("")

    add("## By loop")
    add("")
    add(
        "Loop A is ledger ↔ Razorpay rows; Loop B is settlements ↔ bank credits. Exception "
        "precision and recall are over records: flagged records that are true exceptions, and "
        "true exceptions that were flagged. Category accuracy is over flagged true exceptions."
    )
    add("")
    add(
        "| Preset | Loop | Precision | Recall | Match rate | Ceiling | Exception precision | "
        "Exception recall | Category accuracy | Exceptions | Needs review |"
    )
    add("|---|---|---|---|---|---|---|---|---|---|---|")
    for preset, runs in groups.items():
        for loop in (Loop.A, Loop.B):
            p = _pooled_loop(runs, loop)
            add(
                f"| {preset} | {loop.value} | {_pct(p.precision_bps)} | {_pct(p.recall_bps)} | "
                f"{_pct(p.match_rate_bps)} | {_pct(p.ceiling_bps)} | "
                f"{_pct(p.exception_precision_bps)} | {_pct(p.exception_recall_bps)} | "
                f"{_pct(p.category_accuracy_bps)} | {p.exceptions:,} | {p.needs_review:,} |"
            )
    add("")
    add(
        "**Unsafe accepts** are Loop B accepts of a bank credit that more than one set of "
        "settlements could pay, by the eval's own check (14-day window, no caps borrowed from "
        "the matcher), counted even when the pick is right. **Justified abstentions** are true "
        "Loop B matches left unmatched because their credit is ambiguous. A credit with more "
        "than 40 candidates is too crowded to count and is shown as unchecked, never as safe."
    )
    add("")
    add(
        "| Preset | Unsafe accepts | Unchecked accepts | Justified abstentions | "
        "Unchecked abstentions |"
    )
    add("|---|---|---|---|---|")
    for preset, s in summaries.items():
        add(
            f"| {preset} | {s['unsafe']} | {s['unchecked_accepts']} | "
            f"{s['justified_abstentions']} | {s['unchecked_abstentions']} |"
        )
    add("")

    add("## Ablation")
    add("")
    steps = [name for name, _ in ABLATION] + ([AGENT_STEP] if with_agent else [])
    add(
        "Each step adds one stage to the previous; *time* is the matcher alone, mean per "
        "dataset"
        + (
            ", plus the agent (model calls included) for the agent step."
            if with_agent
            else ". Run with `--agent` to add the controller agent as a fourth step."
        )
    )
    add("")
    add("| Preset | " + " | ".join(steps) + " |")
    add("|---|" + "---|" * len(steps))
    for preset, runs in groups.items():
        cells: list[str] = []
        records = sum(r.records for r in runs)
        for i in range(len(steps)):
            rate = bps(sum(r.ablation[i].records_matched for r in runs), records)
            precision = min((r.ablation[i].precision_bps for r in runs), default=10_000)
            mean_ms = sum(r.ablation[i].match_ms for r in runs) // max(len(runs), 1)
            cells.append(f"{_pct(rate)} ({_pct(precision)}) · {mean_ms:,} ms")
        add(f"| {preset} | " + " | ".join(cells) + " |")
    add("")
    add(
        "Each cell is the pooled match rate, the worst seed's precision in brackets, and the "
        "mean matcher time per dataset."
    )
    add("")

    if with_agent:
        _render_agent(add, summaries, report)

    add("## Funnel")
    add("")
    add(
        "Records consumed at each stage (summed over seeds), and what was left as exceptions. "
        "A rule can fire in a later pass once the records it waited on are consumed, so a "
        "stage's count includes those."
    )
    add("")
    stage_names = ("S1", "S2", "S3", "agent") if with_agent else ("S1", "S2", "S3")
    add(
        "| Preset | Loop | Records | "
        + " | ".join("Agent" if s == "agent" else s for s in stage_names)
        + " | Left in exceptions | Ingest issues |"
    )
    add("|---|---|---|" + "---|" * len(stage_names) + "---|---|")
    for preset, runs in groups.items():
        for loop in (Loop.A, Loop.B):
            records = _loop_total(runs, loop, "records")
            stage_counts = [
                sum(r.metrics.funnel.get(f"{loop.value}:{st}", 0) for r in runs)
                for st in stage_names
            ]
            left = records - sum(stage_counts)
            issues = sum(r.metrics.ingest_issues for r in runs) if loop is Loop.A else 0
            add(
                f"| {preset} | {loop.value} | {records:,} | "
                + " | ".join(f"{c:,}" for c in stage_counts)
                + f" | {left:,} | {issues if loop is Loop.A else '—'} |"
            )
    add("")
    add("Ingest issues (rows ingest couldn't read) are counted once per dataset, on the A row.")
    add("")

    add("## Exception categories")
    add("")
    add(
        "Records per category, pooled over every dataset in the report. *Truth* is ground "
        "truth, *flagged* is what the run assigned, *correct* is both. Categories that ground "
        "truth never uses (ambiguous matches, say) are true matches the matcher left for "
        "review: their precision is 0 by construction."
    )
    add("")
    add("| Category | Truth | Flagged | Correct | Precision | Recall |")
    add("|---|---|---|---|---|---|")
    for c in _pooled_categories(report.runs):
        recall = _pct(c.recall_bps) if c.truth_records else "—"
        precision = _pct(c.precision_bps) if c.flagged_records else "—"
        add(
            f"| `{c.category.value}` | {c.truth_records:,} | {c.flagged_records:,} | "
            f"{c.correct_records:,} | {precision} | {recall} |"
        )
    add("")
    for preset, runs in groups.items():
        add(f"<details><summary>{preset}</summary>")
        add("")
        add("| Category | Truth | Flagged | Correct | Precision | Recall |")
        add("|---|---|---|---|---|---|")
        for c in _pooled_categories(runs):
            recall = _pct(c.recall_bps) if c.truth_records else "—"
            precision = _pct(c.precision_bps) if c.flagged_records else "—"
            add(
                f"| `{c.category.value}` | {c.truth_records:,} | {c.flagged_records:,} | "
                f"{c.correct_records:,} | {precision} | {recall} |"
            )
        add("")
        add("</details>")
        add("")

    add("## Per seed")
    add("")
    add(
        "| Preset | Seed | Records | Precision | Recall | Match rate | Wrong | Unsafe | "
        "Exceptions | Match time |"
    )
    add("|---|---|---|---|---|---|---|---|---|---|")
    for run in report.runs:
        mt = run.metrics
        add(
            f"| {run.preset} | {run.seed} | {run.records:,} | {_pct(mt.precision_bps)} | "
            f"{_pct(mt.recall_bps)} | {_pct(mt.match_rate_bps)} | {len(mt.wrong_matches)} | "
            f"{len(mt.unsafe_accepts)} | {sum(lp.exceptions for lp in mt.loops):,} | "
            f"{run.match_ms:,} ms |"
        )
    add("")

    add("## Unresolved exceptions")
    add("")
    rows = [(run.preset, run.seed, u) for run in report.runs for u in run.metrics.unresolved]
    rows.sort(key=lambda x: (-x[2].amount_at_risk, x[0], x[1], x[2].id))
    truth_counts: dict[str, int] = defaultdict(int)
    for _, _, u in rows:
        key = u.truth if u.truth in ("match", "mixed") else "exception"
        truth_counts[key] += 1
    missed = sum(s["missed_true_matches"] for s in summaries.values())
    add(
        f"Every exception the runs left for a person: {len(rows):,} in total. "
        f"{truth_counts['exception']:,} hold only true exceptions, "
        f"{truth_counts['match']:,} hold only records of true matches the matcher didn't take, "
        f"and {truth_counts['mixed']:,} mix records with different truth labels (a true "
        "match and an exception, or two exception categories). "
        f"In all, {missed:,} true matches were not accepted; one missed match can leave "
        "more than one exception (a ledger entry and its "
        "payment, say). *Truth* is a category when every record is a true exception of it, "
        "`match` when every record belongs to a true match, otherwise `mixed`."
    )
    add("")
    by_category: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for preset, _seed, u in rows:
        cell = by_category[(preset, u.category.value)]
        cell[0] += 1
        cell[1] += u.amount_at_risk
    add("| Preset | Category | Exceptions | ₹ at risk |")
    add("|---|---|---|---|")
    for (preset, category), (count, amount) in sorted(
        by_category.items(), key=lambda kv: (list(groups).index(kv[0][0]), -kv[1][1])
    ):
        add(f"| {preset} | `{category}` | {count:,} | {rupees(amount)} |")
    add("")
    shown = rows[:max_rows] if max_rows >= 0 else rows
    if len(shown) < len(rows):
        add(
            f"The {len(shown):,} largest by ₹ at risk are below; the other "
            f"{len(rows) - len(shown):,} are in `report.json` (`runs[].metrics.unresolved`)."
        )
    else:
        add("All of them, largest ₹ at risk first:")
    add("")
    add("| Preset | Seed | Exception | Loop | Category | ₹ at risk | Records | Truth | Diagnosis |")
    add("|---|---|---|---|---|---|---|---|---|")
    for preset, seed, u in shown:
        add(
            f"| {preset} | {seed} | `{u.id}` | {u.loop.value} | `{u.category.value}` | "
            f"{rupees(u.amount_at_risk)} | {u.records} | {u.truth} | {_cell(u.diagnosis)} |"
        )
    add("")

    add("## Failures")
    add("")
    wrong = [(run.preset, run.seed, w) for run in report.runs for w in run.metrics.wrong_matches]
    if not wrong:
        add("No accepted match was wrong.")
    else:
        add(
            f"Every accepted match that isn't exactly a ground-truth group ({len(wrong)}). "
            "*Should be* gives, for each member in order, the true group it belongs to."
        )
        add("")
        add("| Preset | Seed | Match | Rule | Members | Should be |")
        add("|---|---|---|---|---|---|")
        for preset, seed, w in wrong:
            members = ", ".join(f"{r.kind.value}:{r.id}" for r in w.members)
            add(
                f"| {preset} | {seed} | `{w.id}` | {w.stage.value} `{w.rule}` | {members} | "
                f"{', '.join(w.truth)} |"
            )
    add("")
    unsafe = [(run.preset, run.seed, u) for run in report.runs for u in run.metrics.unsafe_accepts]
    unchecked = sum(s["unchecked_accepts"] for s in summaries.values())
    if not unsafe:
        add(
            "No accept was unsafe."
            if unchecked == 0
            else f"No checked accept was unsafe; {unchecked} accepts were too crowded to check."
        )
    else:
        add(f"Unsafe accepts ({len(unsafe)}): ambiguous credits the matcher accepted anyway.")
        add("")
        add("| Preset | Seed | Match | Credit | Pick was right |")
        add("|---|---|---|---|---|")
        for preset, seed, u in unsafe:
            add(
                f"| {preset} | {seed} | `{u.id}` | `{u.credit_id}` | "
                f"{'yes' if u.correct else 'no'} |"
            )
    add("")
    rejects = sum(r.metrics.gate_rejects for r in report.runs)
    add(f"Gate rejects across all runs: {rejects}.")
    add("")
    return "\n".join(lines)


def _render_agent(
    add: Callable[[str], None], summaries: dict[str, dict[str, int]], report: Report
) -> None:
    add("## Agent")
    add("")
    add(
        "The controller agent works on the clusters of exceptions the matcher left. It sends a "
        "cluster to the model only when the deterministic search finds a candidate resolution "
        "for it; the rest go to review with the matcher's diagnosis. *Auto-resolved* matches "
        "passed the gate and the policy (ADR-022). *False accepts* are auto-resolutions that "
        "aren't exactly a ground-truth group; the false-accept rate is false accepts over "
        "auto-resolutions. *Gate rejects* are agent proposals the gate blocked. *Declined* "
        "counts clusters where the evidence allowed an auto-resolution but the model asked for "
        "review."
    )
    add("")
    add(
        "| Preset | Clusters | Sent to model | Auto-resolved | False accepts (rate) | "
        "Gate rejects | Declined | Left for review | Budget hits | Invalid replies | "
        "Mean steps | Model calls (fresh / cached) | Agent time |"
    )
    add("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for preset, s in summaries.items():
        if "agent_clusters" not in s:
            continue
        add(
            f"| {preset} | {s['agent_clusters']:,} | {s['agent_asked_model']:,} | "
            f"{s['agent_auto_resolved']:,} | {s['agent_false_accepts']} "
            f"({_false_rate(s)}) | {s['agent_gate_rejects']} | "
            f"{s['agent_declined_unique']} | {s['agent_needs_review']:,} | "
            f"{s['agent_unresolved_budget']} | {s['agent_invalid_replies']} | "
            f"{s['agent_mean_steps_x100'] / 100:.2f} | "
            f"{s['agent_llm_fresh']:,} / {s['agent_llm_cached']:,} | "
            f"{s['agent_ms_mean']:,} ms |"
        )
    add("")
    down = sum(s.get("agent_unavailable_runs", 0) for s in summaries.values())
    if down:
        add(
            f"The model was unavailable in {down} dataset(s): their residue went to review "
            "marked *agent unavailable*, and their deterministic matches are unaffected."
        )
        add("")
    add(
        "Mean steps is model turns plus tool calls per cluster sent to the model. Agent time is "
        "the mean per dataset, model calls included; cached replies cost almost nothing, so it "
        "depends on how many calls were fresh."
    )
    add("")
