"""Command-line entry point."""

import argparse
from pathlib import Path

from concord import __version__
from concord.synth import PRESETS, clean_config, generate, preset_config, write_dataset
from concord.synth.checks import check_dataset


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
