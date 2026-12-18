"""Command-line entry point."""

import argparse
import time
from datetime import UTC, datetime
from pathlib import Path

from concord import __version__
from concord.agent import AgentPolicy, AgentRun, run_agent
from concord.audit import (
    INPUT_FILES,
    NO_MODEL,
    AgentSettings,
    record_review,
    record_run,
    replay,
    verify_run,
)
from concord.eval import baseline as ci_baseline
from concord.eval import experiments
from concord.eval.report import Report, read_report, report_id_for, seed_label, write_report
from concord.eval.runner import AgentSetup, DatasetRun, machine, run_all, versions
from concord.eval.score import format_bps, score
from concord.llm import (
    DEFAULT_CACHE_DIR,
    LLMClient,
    LLMUnavailableError,
    OllamaProvider,
    client_from_env,
)
from concord.llm.testing import DownProvider
from concord.match import ALL_STAGES, MatchConfig, inputs_from_texts, run_matcher
from concord.models import Stage
from concord.razorpay.cli import configure as configure_razorpay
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


def _agent_client(args: argparse.Namespace) -> LLMClient | None:
    """The model client the flags ask for: `--llm-down` simulates an outage, `--llm-replay`
    answers from the cache only. Warms the model up first so a cold load doesn't hit the
    per-request timeout."""
    if args.llm_down:
        return LLMClient(DownProvider())
    cache_dir: Path = args.llm_cache
    client = client_from_env(cache_dir, replay_only=args.llm_replay)
    if client is None:
        return None
    provider = client.provider
    if not args.llm_replay and isinstance(provider, OllamaProvider):
        print(f"loading {provider.model} ...", flush=True)
        try:
            provider.warm_up()
        except LLMUnavailableError as exc:
            print(f"model unavailable ({exc}); the agent will send its residue to review")
    return client


def _add_agent_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--agent", action="store_true", help="run the controller agent over the residue"
    )
    parser.add_argument(
        "--llm-cache", type=Path, default=DEFAULT_CACHE_DIR, help="model reply cache directory"
    )
    parser.add_argument(
        "--llm-replay",
        action="store_true",
        help="answer from the reply cache only; a miss counts as the model being down",
    )
    parser.add_argument(
        "--llm-down", action="store_true", help="simulate the model server being down"
    )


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
    # Bytes decoded as they are (no newline translation), so the hashes in the audit log are
    # the files' own SHA-256 and the stored copies reproduce them exactly.
    texts = {name: directory.joinpath(name).read_bytes().decode("utf-8") for name in INPUT_FILES}
    inputs = inputs_from_texts(*(texts[name] for name in INPUT_FILES))
    for issue in inputs.issues:
        print(f"ingest: {issue}")
    config = MatchConfig(stages=_parse_stages(args.stages))
    started = time.perf_counter()
    matched = result = run_matcher(inputs, config)
    agent_line = ""
    agent_run: AgentRun | None = None
    settings: AgentSettings | None = None
    client: LLMClient | None = None
    if args.agent or args.llm_down or args.llm_replay:
        client = _agent_client(args)
        policy = AgentPolicy()
        agent_run = run_agent(inputs, result, client, config, policy)
        if client is not None:
            provider = client.provider
            settings = AgentSettings(
                provider.name, provider.model, getattr(provider, "settings", {}), policy
            )
        else:
            settings = AgentSettings(NO_MODEL, "", {}, policy)
        result = agent_run.result
        usage = agent_run.llm
        agent_line = (
            f"agent: {len(agent_run.accepted)} auto-resolved, "
            f"{sum(1 for d in agent_run.decisions if d.asked_model)} clusters sent to the model, "
            f"{len(agent_run.gate_rejects)} gate rejects"
            + (
                f", model {usage.model}: {usage.fresh} fresh, {usage.cached} cached"
                if usage
                else ""
            )
            + ("" if agent_run.available else " (agent unavailable)")
        )

    # Matching time only (the matcher, then the agent if asked): reading the inputs before
    # and printing or scoring after don't count, so a slow terminal can't lower throughput.
    elapsed_ms = int((time.perf_counter() - started) * 1000)

    print(f"run {result.run_id}")
    for step in result.funnel:
        print(
            f"  loop {step.loop.value} {step.stage.value}: "
            f"{step.matches} matches, {step.records} records"
        )
    print(f"  {len(result.accepted)} accepted, {len(result.exceptions)} exceptions")
    if agent_line:
        print(f"  {agent_line}")
    categories: dict[str, int] = {}
    for x in result.exceptions:
        categories[x.category.value] = categories.get(x.category.value, 0) + 1
    for name in sorted(categories):
        print(f"    {name}: {categories[name]}")

    truth_path = directory / "truth.json"
    truth_json: str | None = None
    if truth_path.is_file():
        truth_json = truth_path.read_bytes().decode("utf-8")
        truth = Truth.model_validate_json(truth_json)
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
        store = SqliteStore(args.db)
        try:
            record_run(
                store,
                texts,
                config,
                matched,
                agent_run,
                settings,
                client.transcript if client is not None else (),
                label=directory.name,
            )
            store.save_extras(result.run_id, datetime.now(UTC), elapsed_ms, truth_json)
        except ValueError as exc:
            raise SystemExit(f"not saved: {exc}") from exc
        print(f"saved to {Path(args.db).as_posix()} with its audit log")
    if args.json is not None:
        Path(args.json).write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")
        print(f"wrote {Path(args.json).as_posix()}")
    return 0


def _replay(args: argparse.Namespace) -> int:
    store = SqliteStore(args.db)
    report = verify_run(store, args.run_id) if args.verify_only else replay(store, args.run_id)
    what = "log" if args.verify_only else "replay"
    if report.ok:
        detail = "" if args.verify_only else f", {report.compared} rebuilt and byte-identical"
        print(f"{report.run_id}: {what} ok ({report.events} events{detail})")
        return 0
    print(f"{report.run_id}: {what} FAILED")
    for problem in report.problems:
        print(f"  {problem}")
    return 1


def _review(args: argparse.Namespace) -> int:
    try:
        record_review(
            SqliteStore(args.db),
            args.run_id,
            args.exception_id,
            args.decision,
            reviewer=args.reviewer,
            note=args.note,
        )
    except (KeyError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    print(f"recorded: {args.reviewer} {args.decision}ed {args.exception_id} in {args.run_id}")
    return 0


def _serve(args: argparse.Namespace) -> int:
    import uvicorn  # only this command needs it

    from concord.api.app import create_app

    if not args.db.is_file():
        raise SystemExit(f"{args.db} doesn't exist; record a run with `concord match --db` first")
    # Loopback only: the API has no sign-in, and it can record review decisions.
    uvicorn.run(create_app(args.db), host="127.0.0.1", port=args.port, log_level="warning")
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
    agent = (
        AgentSetup(_agent_client(args)) if args.agent or args.llm_down or args.llm_replay else None
    )
    vers = versions(agent)
    report_id = report_id_for(presets, seeds, n, config.config_hash(), vers)
    out: Path = args.out or Path("reports") / report_id

    def progress(run: DatasetRun) -> None:
        m = run.metrics
        extra = ""
        if run.agent is not None:
            a = run.agent
            extra = (
                f", agent {a.auto_resolved} resolved / {a.false_accepts} false, "
                f"{a.llm_fresh} fresh + {a.llm_cached} cached calls, {run.agent_ms:,} ms"
            )
        print(
            f"{run.preset} seed {run.seed}: precision {format_bps(m.precision_bps)}, "
            f"match rate {format_bps(m.match_rate_bps)}, {len(m.wrong_matches)} wrong, "
            f"{run.match_ms:,} ms{extra}",
            flush=True,
        )

    runs = run_all(presets, seeds, n, config, progress=progress, agent=agent)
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


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _int_list(text: str, flag: str) -> tuple[int, ...]:
    try:
        values = tuple(int(part) for part in text.split(",") if part.strip())
    except ValueError:
        raise SystemExit(f"{flag} takes comma-separated whole numbers") from None
    if not values:
        raise SystemExit(f"{flag} is empty")
    return values


def _write_experiment(out: Path, name: str, json_text: str, markdown: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.json").write_text(json_text, encoding="utf-8", newline="\n")
    (out / f"{name}.md").write_text(markdown, encoding="utf-8", newline="\n")
    print((out / f"{name}.json").as_posix())
    print((out / f"{name}.md").as_posix())


def _sweep(args: argparse.Namespace) -> int:
    seeds = _parse_seeds(args.seeds)
    known = experiments.sweep_knobs()
    knobs = (
        known if not args.knobs else tuple(k.strip() for k in args.knobs.split(",") if k.strip())
    )
    unknown = [k for k in knobs if k not in known]
    if unknown or not knobs:
        raise SystemExit(f"--knobs takes a comma-separated list of {list(known)}")
    levels = _int_list(args.levels, "--levels")
    if any(not 0 <= level <= 100 for level in levels):
        raise SystemExit("--levels are percentages from 0 to 100")
    if args.n < 1:
        raise SystemExit("--n must be at least 1")

    def progress(point: experiments.SweepPoint) -> None:
        s = point.summary
        print(
            f"{point.knob} at {point.level_pct}% ({point.value}): match rate "
            f"{format_bps(s['match_rate_bps'])}, precision {format_bps(s['precision_bps'])}",
            flush=True,
        )

    report = experiments.run_sweep(seeds, args.n, _now(), knobs, levels, progress)
    _write_experiment(
        args.out, "sweep", report.model_dump_json(indent=2), experiments.render_sweep(report)
    )
    return 0


def _scale(args: argparse.Namespace) -> int:
    if args.preset not in PRESETS:
        raise SystemExit(f"--preset is one of {sorted(PRESETS)}")
    targets = _int_list(args.records, "--records")
    if any(t < 1 for t in targets) or args.repeats < 1:
        raise SystemExit("--records and --repeats must be at least 1")

    def progress(point: experiments.ScalePoint) -> None:
        print(
            f"{point.records:,} records: {point.records_per_second:,} records/s, "
            f"match {point.match_ms:,} ms (median of {point.repeats})",
            flush=True,
        )

    report = experiments.run_scale(args.preset, args.seed, _now(), targets, args.repeats, progress)
    _write_experiment(
        args.out, "scale", report.model_dump_json(indent=2), experiments.render_scale(report)
    )
    return 0


def _charts(args: argparse.Namespace) -> int:
    from concord.eval import charts

    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    if args.eval:
        report = read_report(Path(args.eval))
        presets = ", ".join(report.presets)
        subtitle = (
            f"Match rate after each step, pooled over seeds {seed_label(report.seeds)} "
            f"({presets}; {report.n_orders:,} orders each)."
        )
        path = out / "chart-ablation.svg"
        path.write_text(
            charts.ablation_svg(charts.ablation_rows(report), subtitle),
            encoding="utf-8",
            newline="\n",
        )
        written.append(path)
    if args.sweep:
        sweep = experiments.SweepReport.model_validate_json(
            Path(args.sweep).read_text(encoding="utf-8")
        )
        path = out / "chart-noise-sweep.svg"
        path.write_text(charts.sweep_svg(sweep), encoding="utf-8", newline="\n")
        written.append(path)
    if args.scale:
        scale = experiments.ScaleReport.model_validate_json(
            Path(args.scale).read_text(encoding="utf-8")
        )
        path = out / "chart-scale.svg"
        path.write_text(charts.scale_svg(scale), encoding="utf-8", newline="\n")
        written.append(path)
    if not written:
        raise SystemExit("give at least one of --eval, --sweep, --scale")
    for path in written:
        print(path.as_posix())
    return 0


def _headline(args: argparse.Namespace) -> int:
    from concord.eval import headline

    summary_path: Path = args.summary
    readme_path: Path = args.readme
    readme = readme_path.read_text(encoding="utf-8")
    if args.check:
        h = headline.Headline.model_validate_json(summary_path.read_text(encoding="utf-8"))
        if headline.current_block(readme) != headline.render_results(h):
            print(
                f"{readme_path.as_posix()} doesn't match {summary_path.as_posix()}; "
                "run `concord headline` to regenerate it"
            )
            return 1
        print(f"{readme_path.as_posix()} matches {summary_path.as_posix()}")
        return 0
    if not (args.matcher and args.agent):
        raise SystemExit("give --matcher and --agent report.json files, or --check")
    h = headline.build_headline(read_report(args.matcher), read_report(args.agent))
    # Build the new README first: if its markers are missing, neither file is written.
    try:
        new_readme = headline.replace_block(readme, headline.render_results(h))
    except ValueError as exc:
        raise SystemExit(f"{readme_path.as_posix()}: {exc}") from None
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(h.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    readme_path.write_text(new_readme, encoding="utf-8", newline="\n")
    print(summary_path.as_posix())
    print(readme_path.as_posix())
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
    _add_agent_flags(match)
    match.set_defaults(handler=_match)

    ev = sub.add_parser("eval", help="score the matcher on generated datasets and write a report")
    ev.add_argument("--presets", default="easy,realistic,hard,adversarial")
    ev.add_argument("--seeds", default="100-104", help="e.g. 100-104 or 0,1,2 (held-out: 100+)")
    ev.add_argument("--n", type=int, default=2000, help="orders per dataset")
    ev.add_argument("--out", type=Path, default=None, help="output directory")
    ev.add_argument(
        "--max-rows", type=int, default=200, help="unresolved exceptions shown in report.md"
    )
    _add_agent_flags(ev)
    ev.set_defaults(handler=_eval)

    sw = sub.add_parser("sweep", help="noise sweep: one knob at a time, realistic to adversarial")
    sw.add_argument("--seeds", default="100-104", help="e.g. 100-104 or 0,1,2")
    sw.add_argument("--n", type=int, default=2000, help="orders per dataset")
    sw.add_argument("--knobs", default="", help="comma-separated noise knobs (default: all)")
    sw.add_argument("--levels", default="0,25,50,75,100", help="percent of the adversarial value")
    sw.add_argument("--out", type=Path, default=Path("reports") / "sweep")
    sw.set_defaults(handler=_sweep)

    sc = sub.add_parser("scale", help="throughput at about 1k, 10k and 100k records")
    sc.add_argument("--preset", default="realistic")
    sc.add_argument("--seed", type=int, default=100)
    sc.add_argument("--records", default="1000,10000,100000", help="target record counts")
    sc.add_argument("--repeats", type=int, default=3, help="timed repeats per size (median)")
    sc.add_argument("--out", type=Path, default=Path("reports") / "scale")
    sc.set_defaults(handler=_scale)

    ch = sub.add_parser("charts", help="draw SVG charts from eval, sweep and scale JSON")
    ch.add_argument("--eval", type=Path, default=None, help="report.json from `concord eval`")
    ch.add_argument("--sweep", type=Path, default=None, help="sweep.json from `concord sweep`")
    ch.add_argument("--scale", type=Path, default=None, help="scale.json from `concord scale`")
    ch.add_argument("--out", type=Path, default=Path("docs") / "images")
    ch.set_defaults(handler=_charts)

    hl = sub.add_parser("headline", help="write the README's results tables from final reports")
    hl.add_argument("--matcher", type=Path, default=None, help="report.json without the agent")
    hl.add_argument("--agent", type=Path, default=None, help="report.json with the agent")
    hl.add_argument("--summary", type=Path, default=Path("docs") / "results" / "headline.json")
    hl.add_argument("--readme", type=Path, default=Path("README.md"))
    hl.add_argument("--check", action="store_true", help="check the README matches the summary")
    hl.set_defaults(handler=_headline)

    rep = sub.add_parser(
        "replay", help="rebuild a recorded run from its audit log and check it's byte-identical"
    )
    rep.add_argument("run_id")
    rep.add_argument("--db", type=Path, required=True, help="SQLite results store")
    rep.add_argument(
        "--verify-only", action="store_true", help="check the hash chain without rerunning"
    )
    rep.set_defaults(handler=_replay)

    ver = sub.add_parser("verify", help="check a recorded run's audit hash chain")
    ver.add_argument("run_id")
    ver.add_argument("--db", type=Path, required=True, help="SQLite results store")
    ver.set_defaults(handler=_replay, verify_only=True)

    review = sub.add_parser(
        "review", help="record a human decision on an exception (an audit event; nothing moves)"
    )
    review.add_argument("run_id")
    review.add_argument("exception_id")
    review.add_argument("decision", choices=["accept", "reject"])
    review.add_argument("--reviewer", required=True, help="who decided")
    review.add_argument("--note", default="")
    review.add_argument("--db", type=Path, required=True, help="SQLite results store")
    review.set_defaults(handler=_review)

    serve = sub.add_parser("serve", help="serve the dashboard API over a results store")
    serve.add_argument("--db", type=Path, required=True, help="SQLite results store")
    serve.add_argument("--port", type=int, default=8000)
    serve.set_defaults(handler=_serve)

    gate = sub.add_parser("eval-baseline", help="check (or --update) the CI regression baseline")
    gate.add_argument("--file", type=Path, default=Path("eval/baseline.json"))
    gate.add_argument("--update", action="store_true", help="overwrite the baseline")
    gate.set_defaults(handler=_eval_baseline)

    configure_razorpay(
        sub.add_parser("razorpay", help="seed a Razorpay test-mode account and smoke-run it")
    )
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
