"""The Razorpay test-mode client, seeding steps and smoke run, against an in-memory fake and a
local HTTP server. Nothing here reaches Razorpay."""

import base64
import http.server
import json
import threading
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path
from typing import ClassVar

import pytest

from concord.cli import main
from concord.ingest import IST
from concord.models import ExceptionCategory, Loop, TxnType
from concord.razorpay.api import HttpTransport, RazorpayError, ReconClient, TestModeSeeder
from concord.razorpay.keys import RazorpayConfigError, TestKeys, load_keys, read_dotenv
from concord.razorpay.seeding import (
    Plan,
    capture_and_refund,
    checkout_page,
    create_orders,
    expected_entities,
    load_manifest,
    plan,
    save_manifest,
)
from concord.razorpay.smoke import SmokeError, build, fee_checks, pull
from concord.razorpay.testing import FakeRazorpay

# -- keys ----------------------------------------------------------------------------------------


def test_live_keys_are_refused_without_echoing_them() -> None:
    with pytest.raises(RazorpayConfigError) as caught:
        load_keys({"RAZORPAY_KEY_ID": "rzp_live_SECRETISH", "RAZORPAY_KEY_SECRET": "s"}, None)
    assert "rzp_live_SECRETISH" not in str(caught.value)
    with pytest.raises(RazorpayConfigError):
        TestKeys("rzp_test_", "s")  # a prefix alone isn't a key


def test_missing_keys_and_empty_secret_are_refused() -> None:
    with pytest.raises(RazorpayConfigError, match="not set"):
        load_keys({}, None)
    with pytest.raises(RazorpayConfigError, match="SECRET"):
        load_keys({"RAZORPAY_KEY_ID": "rzp_test_abc"}, None)


def test_dotenv_is_read_and_the_environment_wins(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text(
        "# comment\n\nexport RAZORPAY_KEY_ID='rzp_test_fromfile'\n"
        'RAZORPAY_KEY_SECRET="file secret"\nBROKEN LINE\n',
        encoding="utf-8",
    )
    assert read_dotenv(env)["RAZORPAY_KEY_SECRET"] == "file secret"
    keys = load_keys({}, env)
    assert keys.key_id == "rzp_test_fromfile"
    assert "file secret" not in repr(keys)
    keys = load_keys({"RAZORPAY_KEY_ID": "rzp_test_fromenv"}, env)
    assert (keys.key_id, keys.key_secret) == ("rzp_test_fromenv", "file secret")


def test_the_seeder_refuses_a_non_test_transport() -> None:
    with pytest.raises(RazorpayConfigError):
        TestModeSeeder(FakeRazorpay(key_id="rzp_live_abcdef"))


def test_the_recon_client_has_no_write_methods() -> None:
    public = {name for name in dir(ReconClient) if not name.startswith("_")}
    assert public == {"recon_combined", "order_payments", "settlement"}


def test_ids_with_path_characters_are_refused() -> None:
    client = ReconClient(FakeRazorpay())
    with pytest.raises(ValueError, match="not a Razorpay id"):
        client.order_payments("../payments")


# -- HTTP ----------------------------------------------------------------------------------------


class _Recorder(http.server.BaseHTTPRequestHandler):
    seen: ClassVar[list[tuple[str, str, str, bytes]]] = []
    reply: ClassVar[tuple[int, bytes]] = (200, b"{}")

    def _answer(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        type(self).seen.append((self.command, self.path, self.headers["Authorization"], body))
        status, payload = type(self).reply
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = _answer  # noqa: N815
    do_POST = _answer  # noqa: N815

    def log_message(self, format: str, *args: object) -> None:
        del format, args


@pytest.fixture
def server() -> Iterator[str]:
    _Recorder.seen = []
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Recorder)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_http_transport_sends_basic_auth_and_json(server: str) -> None:
    _Recorder.reply = (200, b'{"id": "order_X", "amount": 19900}')
    transport = HttpTransport(TestKeys("rzp_test_abc", "sec"), base_url=server)
    reply = transport.request("POST", "/v1/orders", body={"amount": 19900})
    assert reply == {"id": "order_X", "amount": 19900}
    method, path, auth, body = _Recorder.seen[-1]
    assert (method, path) == ("POST", "/v1/orders")
    assert auth == "Basic " + base64.b64encode(b"rzp_test_abc:sec").decode()
    assert json.loads(body) == {"amount": 19900}

    _Recorder.reply = (200, b'{"entity": "collection", "count": 0, "items": []}')
    assert ReconClient(transport).recon_combined(date(2026, 12, 17)) == []
    assert _Recorder.seen[-1][1] == (
        "/v1/settlements/recon/combined?year=2026&month=12&day=17&count=1000&skip=0"
    )


def test_http_errors_carry_razorpay_codes(server: str) -> None:
    _Recorder.reply = (
        400,
        b'{"error": {"code": "BAD_REQUEST_ERROR", "description": "The id does not exist"}}',
    )
    transport = HttpTransport(TestKeys("rzp_test_abc", "sec"), base_url=server)
    with pytest.raises(RazorpayError) as caught:
        transport.request("GET", "/v1/orders/order_X/payments")
    assert (caught.value.status, caught.value.code) == (400, "BAD_REQUEST_ERROR")
    _Recorder.reply = (200, b"[1, 2]")
    with pytest.raises(RazorpayError, match="NOT_OBJECT"):
        transport.request("GET", "/v1/x")


def test_an_unreachable_server_is_a_razorpay_error() -> None:
    transport = HttpTransport(
        TestKeys("rzp_test_abc", "sec"), base_url="http://127.0.0.1:9", timeout_s=2
    )
    with pytest.raises(RazorpayError, match="UNREACHABLE"):
        transport.request("GET", "/v1/orders")


# -- the whole flow, against the fake ----------------------------------------------------------


def _today(fake: FakeRazorpay) -> date:
    return datetime.fromtimestamp(fake.now.timestamp(), IST).date()


def _seeded(tmp_path: Path, fake: FakeRazorpay, n: int = 6) -> Path:
    directory = tmp_path / "run"
    manifest = plan("T1", 3, n, fake.key_id)
    save_manifest(directory, manifest)
    create_orders(TestModeSeeder(fake), manifest, directory)
    for order in manifest.orders:
        assert order.order_id is not None
        if order.plan is not Plan.LEAVE_UNPAID:
            fake.pay(order.order_id)
    capture_and_refund(ReconClient(fake), TestModeSeeder(fake), manifest, directory)
    return directory


def test_plan_is_deterministic_and_covers_every_fate() -> None:
    a, b = plan("T1", 3, 6, "rzp_test_x"), plan("T1", 3, 6, "rzp_test_x")
    assert a == b
    assert [o.plan for o in a.orders] == [
        Plan.PAY, Plan.FULL_REFUND, Plan.PARTIAL_REFUND, Plan.PAY, Plan.PAY, Plan.LEAVE_UNPAID
    ]  # fmt: skip
    partial = a.orders[2]
    assert 100 <= partial.refund_amount < partial.amount
    assert a.orders[1].refund_amount == a.orders[1].amount
    with pytest.raises(ValueError, match="at least 4"):
        plan("T1", 3, 3, "rzp_test_x")
    with pytest.raises(ValueError, match="letters and digits"):
        plan("T-1", 3, 4, "rzp_test_x")


def test_steps_resume_without_repeating_work(tmp_path: Path) -> None:
    fake = FakeRazorpay()
    directory = _seeded(tmp_path, fake)
    manifest = load_manifest(directory)
    orders, refunds = len(fake.orders), len(fake.refunds)
    assert refunds == 2
    assert create_orders(TestModeSeeder(fake), manifest, directory) == []
    log = capture_and_refund(ReconClient(fake), TestModeSeeder(fake), manifest, directory)
    assert (len(fake.orders), len(fake.refunds)) == (orders, refunds)
    assert not any(line.startswith(("captured", "refunded")) for line in log)
    assert all(p.status == "captured" or p.status == "refunded" for p in fake.payments.values())


def test_capture_skips_failed_attempts_and_waits_for_unpaid_orders(tmp_path: Path) -> None:
    fake = FakeRazorpay()
    directory = tmp_path / "run"
    manifest = plan("T2", 1, 4, fake.key_id)
    create_orders(TestModeSeeder(fake), manifest, directory)
    first = manifest.orders[0].order_id
    assert first is not None
    fake.fail_payment(first)
    log = capture_and_refund(ReconClient(fake), TestModeSeeder(fake), manifest, directory)
    assert any("no captured payment yet" in line for line in log)
    assert expected_entities(manifest) == {}
    fake.pay(first)
    capture_and_refund(ReconClient(fake), TestModeSeeder(fake), manifest, directory)
    assert len(expected_entities(manifest)) == 1


def test_checkout_page_has_the_key_id_only_and_no_button_for_unpaid(tmp_path: Path) -> None:
    fake = FakeRazorpay()
    directory = tmp_path / "run"
    manifest = plan("T3", 1, 4, fake.key_id)
    create_orders(TestModeSeeder(fake), manifest, directory)
    page = checkout_page(manifest)
    assert fake.key_id in page
    assert page.count("data-order=") == 3
    assert "checkout.razorpay.com/v1/checkout.js" in page


def test_recon_paging_reads_every_row() -> None:
    fake = FakeRazorpay()
    seeder = TestModeSeeder(fake)
    for n in range(5):
        order = seeder.create_order(10_000 + n * 100, f"INV-P{n}", {})
        fake.pay(str(order["id"]), capture=True)
    fake.settle()
    rows = ReconClient(fake).recon_combined(_today(fake), page_size=2)
    assert len(rows) == 5
    assert sum(1 for method, path in fake.calls if "recon" in path and method == "GET") == 3


def test_pull_waits_for_the_settlement_then_writes_recon(tmp_path: Path) -> None:
    fake = FakeRazorpay()
    directory = _seeded(tmp_path, fake)
    manifest = load_manifest(directory)
    logged: list[str] = []
    result = pull(ReconClient(fake), manifest, directory, lambda: _today(fake), wait_s=0,
                  log=logged.append)  # fmt: skip
    assert len(result.missing) == len(expected_entities(manifest))
    assert "run pull again" in logged[-1]

    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        fake.settle()

    ticks = iter(range(100))
    result = pull(
        ReconClient(fake),
        manifest,
        directory,
        lambda: _today(fake),
        wait_s=300,
        poll_s=60,
        sleep=sleep,
        clock=lambda: float(next(ticks)),
        log=logged.append,
    )
    assert slept == [60]
    assert result.missing == {}
    envelope = json.loads((directory / "recon.json").read_text(encoding="utf-8"))
    assert envelope["count"] == len(expected_entities(manifest))
    reloaded = load_manifest(directory)
    assert all("error" in str(v) for v in reloaded.settlement_api.values())


def test_the_smoke_run_reconciles_a_settlement_end_to_end(tmp_path: Path) -> None:
    fake = FakeRazorpay(settlement_fetch_available=True)
    directory = _seeded(tmp_path, fake)
    fake.settle()
    pull(ReconClient(fake), load_manifest(directory), directory, lambda: _today(fake), wait_s=0)
    run = build(directory, "easy")
    assert run.passed
    assert len(run.reconciled_settlements) == 1
    assert sum(m.wrong for m in run.metrics.loops) == 0
    loop_a = run.metrics.loops[0]
    assert loop_a.correct == loop_a.true_matches == 5  # every paid order, refunds included
    unpaid = [e for e in run.truth.exceptions if e.category is ExceptionCategory.ORPHAN_LEDGER]
    assert len(unpaid) == 1
    report = (directory / "report.md").read_text(encoding="utf-8")
    assert "PASS" in report.splitlines()[0]
    assert "equals Σ credit - Σ debit" in report
    for name in ("ledger.csv", "bank.csv", "truth.json", "config.json"):
        assert (directory / name).is_file()
    assert main(["match", str(directory)]) == 0


def test_rows_from_other_activity_are_orphans_not_failures(tmp_path: Path) -> None:
    fake = FakeRazorpay()
    directory = _seeded(tmp_path, fake)
    stranger = TestModeSeeder(fake).create_order(55_500, "OTHER-1", {})
    fake.pay(str(stranger["id"]), capture=True)
    fake.settle()
    pull(ReconClient(fake), load_manifest(directory), directory, lambda: _today(fake), wait_s=0)
    run = build(directory, "easy")
    assert run.passed
    orphans = [e for e in run.truth.exceptions if e.category is ExceptionCategory.ORPHAN_PAYMENT]
    assert len(orphans) == 1
    assert orphans[0].loop is Loop.A


def test_build_refuses_when_rows_are_missing(tmp_path: Path) -> None:
    fake = FakeRazorpay()
    directory = _seeded(tmp_path, fake)
    (directory / "recon.json").write_text('{"entity": "collection", "count": 0, "items": []}')
    with pytest.raises(SmokeError, match="run pull again"):
        build(directory)


def test_fee_checks_find_the_rate_the_fake_charges(tmp_path: Path) -> None:
    fake = FakeRazorpay(fee_bps=236)
    directory = _seeded(tmp_path, fake)
    fake.settle()
    pull(ReconClient(fake), load_manifest(directory), directory, lambda: _today(fake), wait_s=0)
    run = build(directory, "easy")
    pays = [f for f in run.fees if f.type is TxnType.PAYMENT]
    assert pays
    assert all(f.net_ok and 236 in f.rates_bps for f in pays)
    refunds = [f for f in fee_checks(run.txns) if f.type is TxnType.REFUND]
    assert len(refunds) == 2
    assert all(f.net_ok for f in refunds)


def test_cli_reports_missing_keys_in_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)
    monkeypatch.delenv("RAZORPAY_KEY_SECRET", raising=False)
    with pytest.raises(SystemExit) as caught:
        main(["razorpay", "seed", "--env-file", str(tmp_path / "none.env"), "--out",
              str(tmp_path / "run")])  # fmt: skip
    assert "RAZORPAY_KEY_ID is not set" in str(caught.value)
    assert not (tmp_path / "run").exists()
