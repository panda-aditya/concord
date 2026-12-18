"""`concord razorpay ...`: the test-mode seeding and smoke run, one resumable step at a time.

concord razorpay seed --orders 6        # plan and create test orders; writes checkout.html
concord razorpay checkout DIR           # serve the checkout page on 127.0.0.1 to pay them
concord razorpay capture DIR            # capture payments, issue the planned refunds
concord razorpay pull DIR               # wait for the settlement, fetch its recon rows
concord razorpay build DIR              # ledger, bank, truth; run the pipeline; report.md
concord razorpay simulate DIR           # not settled yet: a labelled simulated settlement
"""

import argparse
import http.server
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from concord.ingest import IST
from concord.razorpay.api import HttpTransport, RazorpayError, ReconClient, TestModeSeeder
from concord.razorpay.keys import RazorpayConfigError, load_keys
from concord.razorpay.seeding import (
    CHECKOUT_PAGE,
    capture_and_refund,
    checkout_page,
    create_orders,
    load_manifest,
    plan,
    save_manifest,
)
from concord.razorpay.simulate import SIMULATED_DIR, simulate
from concord.razorpay.smoke import REPORT, SmokeError, build, pull
from concord.synth import PRESETS

RUNS_DIR = Path(".concord/razorpay")


def _transport(args: argparse.Namespace) -> HttpTransport:
    return HttpTransport(load_keys(dotenv=args.env_file))


def _seed(args: argparse.Namespace) -> int:
    transport = _transport(args)
    run_tag = args.tag or datetime.now(UTC).strftime("%y%m%d%H%M")
    directory: Path = args.out or RUNS_DIR / run_tag
    if (directory / "manifest.json").exists():
        manifest = load_manifest(directory)
        _same_key(manifest.key_id, transport.key_id)
        print(f"resuming {directory}")
    else:
        manifest = plan(run_tag, args.seed, args.orders, transport.key_id)
        save_manifest(directory, manifest)
    seeder = TestModeSeeder(transport)
    for line in create_orders(ReconClient(transport), seeder, manifest, directory):
        print(line)
    page = directory / CHECKOUT_PAGE
    page.write_text(checkout_page(manifest), encoding="utf-8", newline="\n")
    print(f"run directory: {directory}")
    print(f"next: concord razorpay checkout {directory}  (pay the orders in test mode)")
    return 0


def _checkout(args: argparse.Namespace) -> int:
    directory: Path = args.dir
    page = (directory / CHECKOUT_PAGE).read_bytes()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path not in ("/", f"/{CHECKOUT_PAGE}"):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"checkout page: http://127.0.0.1:{server.server_port}/  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _capture(args: argparse.Namespace) -> int:
    transport = _transport(args)
    manifest = load_manifest(args.dir)
    _same_key(manifest.key_id, transport.key_id)
    log = capture_and_refund(ReconClient(transport), TestModeSeeder(transport), manifest, args.dir)
    for line in log:
        print(line)
    print(f"next: concord razorpay pull {args.dir}")
    return 0


def _pull(args: argparse.Namespace) -> int:
    transport = _transport(args)
    manifest = load_manifest(args.dir)
    _same_key(manifest.key_id, transport.key_id)
    result = pull(
        ReconClient(transport),
        manifest,
        args.dir,
        today=lambda: datetime.now(IST).date(),
        wait_s=args.wait,
        poll_s=args.poll,
    )
    settlements = sorted({str(r.get("settlement_id")) for r in result.kept})
    print(f"{len(result.kept)} recon rows in {len(settlements)} settlements written")
    if result.missing:
        print(json.dumps(result.missing, indent=2))
        return 1
    print(f"next: concord razorpay build {args.dir}")
    return 0


def _simulate(args: argparse.Namespace) -> int:
    transport = _transport(args)
    manifest = load_manifest(args.dir)
    _same_key(manifest.key_id, transport.key_id)
    out: Path = args.out or args.dir / SIMULATED_DIR
    if out.resolve() == args.dir.resolve():
        raise SmokeError("the simulated dataset needs its own directory, not the run's")
    sim = simulate(ReconClient(transport), manifest, out)
    when = datetime.fromtimestamp(sim.settled_at, IST).strftime("%Y-%m-%d %H:%M IST")
    print(f"SIMULATED settlement {sim.settlement_id}: {len(sim.rows)} rows, settled {when}")
    print(f"next: concord razorpay build {out}")
    return 0


def _build(args: argparse.Namespace) -> int:
    run = build(args.dir, args.bank_preset)
    print(f"{'PASS' if run.passed else 'FAIL'}: report at {args.dir / REPORT}")
    return 0 if run.passed else 1


def _same_key(planned: str, current: str) -> None:
    if planned != current:
        raise SystemExit("this run was seeded with a different test key; use the same .env")


def _guard(step: Callable[[argparse.Namespace], int]) -> Callable[[argparse.Namespace], int]:
    """Turn the failures a step expects (no keys, an API error, rows not settled yet) into a
    one-line message instead of a traceback."""

    def run(args: argparse.Namespace) -> int:
        try:
            return step(args)
        except (
            RazorpayConfigError,
            RazorpayError,
            SmokeError,
            FileNotFoundError,
            ValueError,
        ) as exc:
            raise SystemExit(f"razorpay: {exc}") from exc

    return run


def configure(rzp: argparse.ArgumentParser) -> None:
    """Add the steps to the `concord razorpay` parser."""
    steps = rzp.add_subparsers(dest="razorpay_command", required=True)

    def with_env(p: argparse.ArgumentParser) -> None:
        p.add_argument("--env-file", type=Path, default=Path(".env"), help="where the keys are")

    seed = steps.add_parser("seed", help="plan and create test orders, write the checkout page")
    seed.add_argument("--orders", type=int, default=6, help="orders to create (at least 4)")
    seed.add_argument("--seed", type=int, default=0)
    seed.add_argument("--tag", default=None, help="run tag (letters and digits); default: time")
    seed.add_argument("--out", type=Path, default=None, help=f"default: {RUNS_DIR}/<tag>")
    with_env(seed)
    seed.set_defaults(handler=_guard(_seed))

    checkout = steps.add_parser("checkout", help="serve the checkout page on 127.0.0.1")
    checkout.add_argument("dir", type=Path)
    checkout.add_argument("--port", type=int, default=8765)
    checkout.set_defaults(handler=_guard(_checkout))

    capture = steps.add_parser("capture", help="capture payments and issue the planned refunds")
    capture.add_argument("dir", type=Path)
    with_env(capture)
    capture.set_defaults(handler=_guard(_capture))

    pull_p = steps.add_parser("pull", help="wait for settlement and fetch the recon rows")
    pull_p.add_argument("dir", type=Path)
    pull_p.add_argument("--wait", type=float, default=1800.0, help="seconds to keep polling")
    pull_p.add_argument("--poll", type=float, default=60.0, help="seconds between polls")
    with_env(pull_p)
    pull_p.set_defaults(handler=_guard(_pull))

    simulate_p = steps.add_parser(
        "simulate", help="before settlement: a dataset with a labelled simulated settlement"
    )
    simulate_p.add_argument("dir", type=Path)
    simulate_p.add_argument("--out", type=Path, default=None, help=f"default: DIR/{SIMULATED_DIR}")
    with_env(simulate_p)
    simulate_p.set_defaults(handler=_guard(_simulate))

    build_p = steps.add_parser("build", help="build ledger, bank and truth; run the pipeline")
    build_p.add_argument("dir", type=Path)
    build_p.add_argument("--bank-preset", choices=sorted(PRESETS), default="realistic")
    build_p.set_defaults(handler=_guard(_build))
