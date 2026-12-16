"""Command-line entry point."""

import argparse
from datetime import UTC, datetime
from pathlib import Path

from concord import __version__
from concord.eval import baseline as ci_baseline
from concord.eval.report import Report, report_id_for, write_report
from concord.eval.runner import DatasetRun, machine, run_all, versions
from concord.eval.score import format_bps, score
from concord.match import ALL_STAGES, MatchConfig, load_inputs, run_matcher
from concord.models import Stage
from concord.store import SqliteStore
from concord.synth import (
    DATASET_FILES,
    PRESETS,
    clean_config,
    generate,
    preset_config,
    write_dataset,
)
from concord.synth.checks import check_dataset
from concord.synth.truth import Truth


def _make_dataset(args: argparse.Namespace) -> int:
    preset: str = args.preset
    n: int = args.n
    seed: int = args.seed
    try:
        config = clean_config(n) if preset == "clean" else preset_config(preset, n)
    except ValueError as exc:
        raise SystemExit(f"invalid dataset parameters: {exc}") from None
    dataset = generate(config, seed)
    problems = check_dataset(dataset)
    if problems:
        for problem in problems:
            print(f"check failed: {problem}")
        return 1
    out: Path = args.out or Path("data") / f"{preset}-s{seed}-n{n}"
    for path in write_dataset(dataset, out):
        print(path.as_posix())
    truth = dataset.truth
    print(
        f"{len(dataset.ledger_rows)} ledger rows, {len(dataset.recon_rows)} recon rows, "
        f"{len(dataset.bank_lines)} bank lines; {len(truth.matches)} true matches, "
        f"{len(truth.exceptions)} true exceptions, {len(truth.duplicates)} duplicates"
    )
    return 0


def _parse_stages(text: str) -> tuple[Stage, ...]:
    names = [part.strip().upper() for part in text.split(",") if part.strip()]
    valid = {s.value: s for s in ALL_STAGES}
    unknown = [n for n in names if n not in valid]
    if unknown or not names:
        raise SystemExit(f"--stages takes a comma-separated list of {sorted(valid)}")
    return tuple(valid[n] for n in names)


def _same_file(a: Path, b: Path) -> bool:
    """Whether two paths are the same file: the same resolved path, or (for files that
    exist) the same file on disk, which also catches hard links."""
    if a.resolve() == b.resolve():
        return True
    try:
        return a.exists() and b.exists() and a.samefile(b)
    except OSError:
        return False


def _match(args: argparse.Namespace) -> int:
    directory: Path = args.dataset
    if not directory.is_dir():
        raise SystemExit(f"{directory} is not a directory")
    outputs = [Path(p) for p in (args.db, args.json) if p is not None]
    if len(outputs) == 2 and _same_file(*outputs):
        raise SystemExit("--db and --json must be different files")
    dataset_files = [directory.joinpath(name) for name in DATASET_FILES]
    if any(_same_file(out, f) for out in outputs for f in dataset_files):
        raise SystemExit("--db and --json must not overwrite the dataset's files")
    inputs = load_inputs(directory)
    for issue in inputs.issues:
        print(f"ingest: {issue}")
    config = MatchConfig(stages=_parse_stages(args.stages))
    result = run_matcher(inputs, config)

    print(f"run {result.run_id}")
    for step in result.funnel:
        print(
            f"  loop {step.loop.value} {step.stage.value}: "
            f"{step.matches} matches, {step.records} records"
        )
    print(f"  {len(result.accepted)} accepted, {len(result.exceptions)} exceptions")
    categories: dict[str, int] = {}
    for x in result.exceptions:
        categories[x.category.value] = categories.get(x.category.value, 0) + 1
    for name in sorted(categories):
        print(f"    {name}: {categories[name]}")

    truth_path = directory / "truth.json"
    if truth_path.is_file():
        truth = Truth.model_validate_json(truth_path.read_text(encoding="utf-8"))
        s = score(result, truth)
        for loop in s.loops:
            print(
                f"  loop {loop.loop.value}: precision {format_bps(loop.precision_bps)}, "
                f"recall {format_bps(loop.recall_bps)}, match rate "
                f"{format_bps(loop.match_rate_bps)} (ceiling {format_bps(loop.ceiling_bps)})"
            )
        print(
            f"  overall: precision {format_bps(s.precision_bps)}, recall "
            f"{format_bps(s.recall_bps)}, match rate {format_bps(s.match_rate_bps)} "
            f"(ceiling {format_bps(s.ceiling_bps)}), {len(s.wrong_matches)} wrong"
        )
    if args.db is not None:
        SqliteStore(args.db).save_run(result, label=directory.name)
        print(f"saved to {Path(args.db).as_posix()}")
    if args.json is not None:
        Path(args.json).write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")
        print(f"wrote {Path(args.json).as_posix()}")
    return 0


def _parse_seeds(text: str) -> tuple[int, ...]:
    """`100-104` or `0,1,5` (or a mix) -> the seeds, in the order given, without repeats."""
    seeds: list[int] = []
    try:
        for part in (p.strip() for p in text.split(",")):
            if not part:
                continue
            if "-" in part.lstrip("-"):
                lo, hi = part.split("-", 1)
                first, last = int(lo), int(hi)
                if last < first:
                    raise ValueError(part)
                seeds.extend(range(first, last + 1))
            else:
                seeds.append(int(part))
    except ValueError:
        raise SystemExit("--seeds takes seeds like 100-104 or 0,1,2") from None
    if not seeds or any(s < 0 for s in seeds):
        raise SystemExit("--seeds takes seeds like 100-104 or 0,1,2")
    return tuple(dict.fromkeys(seeds))


def _eval(args: argparse.Namespace) -> int:
    presets = tuple(dict.fromkeys(p.strip() for p in str(args.presets).split(",") if p.strip()))
    unknown = [p for p in presets if p not in PRESETS]
    if unknown or not presets:
        raise SystemExit(f"--presets takes a comma-separated list of {sorted(PRESETS)}")
    seeds = _parse_seeds(args.seeds)
    n: int = args.n
    if n < 1:
        raise SystemExit("--n must be at least 1")
    config = MatchConfig()
    vers = versions()
    report_id = report_id_for(presets, seeds, n, config.config_hash(), vers)
    out: Path = args.out or Path("reports") / report_id

    def progress(run: DatasetRun) -> None:
        m = run.metrics
        print(
            f"{run.preset} seed {run.seed}: precision {format_bps(m.precision_bps)}, "
            f"match rate {format_bps(m.match_rate_bps)}, {len(m.wrong_matches)} wrong, "
            f"{run.match_ms:,} ms",
            flush=True,
        )

    runs = run_all(presets, seeds, n, config, progress=progress)
    report = Report(
        report_id=report_id,
        generated_at=datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        versions=vers,
        match_config_hash=config.config_hash(),
        match_config=config.model_dump(mode="json"),
        presets=presets,
        seeds=seeds,
        n_orders=n,
        machine=machine(),
        runs=tuple(runs),
    )
    for path in write_report(report, out, max_rows=args.max_rows):
        print(path.as_posix())
    return 0


def _eval_baseline(args: argparse.Namespace) -> int:
    path: Path = args.file
    current = ci_baseline.measure()
    if args.update:
        ci_baseline.save(current, path)
        print(f"wrote {path.as_posix()}")
        return 0
    if not path.exists():
        print(f"no baseline at {path.as_posix()}; create one with --update")
        return 1
    ok, lines = ci_baseline.compare(current, ci_baseline.load(path))
    for line in lines:
        print(line)
    print("regression gate passed" if ok else "regression gate FAILED")
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="concord", description="Concord reconciliation.")
    parser.add_argument("--version", action="version", version=f"concord {__version__}")
    sub = parser.add_subparsers(dest="command")

    make = sub.add_parser("make-dataset", help="generate a synthetic dataset with ground truth")
    make.add_argument("--preset", choices=[*sorted(PRESETS), "clean"], default="realistic")
    make.add_argument("--seed", type=int, default=0)
    make.add_argument("--n", type=int, default=500, help="number of orders")
    make.add_argument("--out", type=Path, default=None, help="output directory")
    make.set_defaults(handler=_make_dataset)

    match = sub.add_parser("match", help="run the deterministic matcher on a dataset directory")
    match.add_argument("dataset", type=Path, help="directory with ledger.csv, recon.json, bank.csv")
    match.add_argument("--stages", default="S1,S2,S3", help="stages to run, e.g. S1,S2")
    match.add_argument("--db", type=Path, default=None, help="SQLite results store to save to")
    match.add_argument("--json", type=Path, default=None, help="write the full result as JSON")
    match.set_defaults(handler=_match)

    ev = sub.add_parser("eval", help="score the matcher on generated datasets and write a report")
    ev.add_argument("--presets", default="easy,realistic,hard,adversarial")
    ev.add_argument("--seeds", default="100-104", help="e.g. 100-104 or 0,1,2 (held-out: 100+)")
    ev.add_argument("--n", type=int, default=2000, help="orders per dataset")
    ev.add_argument("--out", type=Path, default=None, help="output directory")
    ev.add_argument(
        "--max-rows", type=int, default=200, help="unresolved exceptions shown in report.md"
    )
    ev.set_defaults(handler=_eval)

    gate = sub.add_parser("eval-baseline", help="check (or --update) the CI regression baseline")
    gate.add_argument("--file", type=Path, default=Path("eval/baseline.json"))
    gate.add_argument("--update", action="store_true", help="overwrite the baseline")
    gate.set_defaults(handler=_eval_baseline)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 0
    return int(handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
