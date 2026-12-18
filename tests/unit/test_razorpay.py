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
from concord.ingest import IST, derive_settlements
from concord.models import ExceptionCategory, Loop, RazorpayTxn, TxnType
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
from concord.razorpay.simulate import SIMULATED_DIR, settle_time, simulate, simulated_ids
from concord.razorpay.smoke import (
    SmokeError,
    build,
    build_truth,
    fee_checks,
    pull,
    simulated_note,
)
from concord.razorpay.testing import FakeRazorpay
from concord.synth import preset_config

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
    assert public == {
        "recon_combined",
        "order_payments",
        "orders_by_receipt",
        "payment_refunds",
        "settlement",
    }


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
    create_orders(ReconClient(fake), TestModeSeeder(fake), manifest, directory)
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
    with pytest.raises(ValueError, match="4 to 100"):
        plan("T1", 3, 3, "rzp_test_x")
    for tag in ("T-1", "\uff34" + "1", "A" * 21):
        with pytest.raises(ValueError, match="ASCII letters and digits"):
            plan(tag, 3, 4, "rzp_test_x")
    longest = plan("A" * 20, 3, 100, "rzp_test_x")
    assert max(len(o.receipt) for o in longest.orders) <= 40
    with pytest.raises(ValueError, match="test-mode key"):
        plan("T1", 3, 4, "rzp_live_x")


def test_steps_resume_without_repeating_work(tmp_path: Path) -> None:
    fake = FakeRazorpay()
    directory = _seeded(tmp_path, fake)
    manifest = load_manifest(directory)
    orders, refunds = len(fake.orders), len(fake.refunds)
    assert refunds == 2
    assert create_orders(ReconClient(fake), TestModeSeeder(fake), manifest, directory) == []
    log = capture_and_refund(ReconClient(fake), TestModeSeeder(fake), manifest, directory)
    assert (len(fake.orders), len(fake.refunds)) == (orders, refunds)
    assert not any(line.startswith(("captured", "refunded")) for line in log)
    assert all(p.status == "captured" or p.status == "refunded" for p in fake.payments.values())


def test_capture_skips_failed_attempts_and_waits_for_unpaid_orders(tmp_path: Path) -> None:
    fake = FakeRazorpay()
    directory = tmp_path / "run"
    manifest = plan("T2", 1, 4, fake.key_id)
    create_orders(ReconClient(fake), TestModeSeeder(fake), manifest, directory)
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
    create_orders(ReconClient(fake), TestModeSeeder(fake), manifest, directory)
    page = checkout_page(manifest)
    assert fake.key_id in page
    assert page.count("data-order=") == 3
    assert "checkout.razorpay.com/v1/checkout.js" in page


def test_a_recon_page_that_may_be_cut_short_is_an_error() -> None:
    fake = FakeRazorpay()
    seeder = TestModeSeeder(fake)
    for n in range(5):
        order = seeder.create_order(10_000 + n * 100, f"INV-P{n}", {})
        fake.pay(str(order["id"]), capture=True)
    fake.settle()
    client = ReconClient(fake)
    assert len(client.recon_combined(_today(fake))) == 5
    # Five rows in one settlement: 5 rows fill a page if `count` counts rows, and 1 settlement
    # fills one if it counts settlements. Either page may have been cut short.
    with pytest.raises(RazorpayError, match="MAYBE_TRUNCATED"):
        client.recon_combined(_today(fake), count=5)
    with pytest.raises(RazorpayError, match="MAYBE_TRUNCATED"):
        client.recon_combined(_today(fake), count=1)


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


# -- review fixes --------------------------------------------------------------------------------


@pytest.fixture
def second_server() -> Iterator[tuple[str, list[str]]]:
    """A server that records the Authorization header of anything it receives."""
    received: list[str] = []

    class Sink(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            received.append(str(self.headers.get("Authorization")))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, format: str, *args: object) -> None:
            del format, args

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Sink)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}", received
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_redirects_are_refused_and_credentials_stay_put(
    second_server: tuple[str, list[str]],
) -> None:
    target, received = second_server

    class Redirect(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(302)
            self.send_header("Location", target + "/stolen")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            del format, args

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        transport = HttpTransport(
            TestKeys("rzp_test_abc", "sec"), base_url=f"http://127.0.0.1:{httpd.server_port}"
        )
        with pytest.raises(RazorpayError, match="REDIRECT"):
            transport.request("GET", "/v1/orders")
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert received == []


def test_an_order_whose_reply_was_lost_is_adopted_not_created_again(tmp_path: Path) -> None:
    fake = FakeRazorpay()
    directory = tmp_path / "run"
    manifest = plan("T4", 1, 4, fake.key_id)
    fake.lose_next_reply = True
    with pytest.raises(RazorpayError, match="UNREACHABLE"):
        create_orders(ReconClient(fake), TestModeSeeder(fake), manifest, directory)
    assert len(fake.orders) == 1
    assert manifest.orders[0].order_id is None
    log = create_orders(ReconClient(fake), TestModeSeeder(fake), manifest, directory)
    assert len(fake.orders) == 4
    assert log[0].startswith("found ")
    assert manifest.orders[0].order_id in fake.orders


def test_a_refund_whose_reply_was_lost_is_found_not_issued_again(tmp_path: Path) -> None:
    fake = FakeRazorpay()
    directory = tmp_path / "run"
    manifest = plan("T5", 1, 4, fake.key_id)
    create_orders(ReconClient(fake), TestModeSeeder(fake), manifest, directory)
    for order in manifest.orders[:3]:
        assert order.order_id is not None
        fake.pay(order.order_id, capture=True)  # no capture call, so the first POST is a refund
    fake.lose_next_reply = True
    with pytest.raises(RazorpayError, match="UNREACHABLE"):
        capture_and_refund(ReconClient(fake), TestModeSeeder(fake), manifest, directory)
    assert len(fake.refunds) == 1
    capture_and_refund(ReconClient(fake), TestModeSeeder(fake), manifest, directory)
    assert len(fake.refunds) == 2  # the lost one, and order 3's; order 2's isn't repeated
    full = manifest.orders[1]
    assert [r.amount for r in full.refunds] == [full.amount]


def test_a_failed_refund_is_not_booked_and_is_issued_again(tmp_path: Path) -> None:
    fake = FakeRazorpay(refund_status="failed")
    directory = _seeded(tmp_path, fake)
    manifest = load_manifest(directory)
    assert all(not r.live for o in manifest.orders for r in o.refunds)
    assert not any(e.startswith("rfnd_") for e in expected_entities(manifest))
    fake.refund_status = "processed"
    log = capture_and_refund(ReconClient(fake), TestModeSeeder(fake), manifest, directory)
    assert any("failed" in line for line in log)
    assert sum(line.startswith("refunded") for line in log) == 2
    full = manifest.orders[1]
    assert sorted(r.status for r in full.refunds) == ["failed", "processed"]
    fake.settle()
    pull(ReconClient(fake), manifest, directory, lambda: _today(fake), wait_s=0)
    run = build(directory, "easy")
    assert run.passed
    ledger = (directory / "ledger.csv").read_text(encoding="utf-8")
    assert ",cancelled," in ledger


def test_resuming_with_another_key_or_a_live_manifest_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "run"
    save_manifest(directory, plan("T6", 1, 4, "rzp_test_AccountA"))
    account_b = FakeRazorpay(key_id="rzp_test_AccountB")
    # Never the real API, even if the key check regresses.
    monkeypatch.setattr("concord.razorpay.cli._transport", lambda args: account_b)
    with pytest.raises(SystemExit, match="different test key"):
        main(["razorpay", "seed", "--out", str(directory), "--env-file", str(tmp_path / "x")])
    assert account_b.orders == {}
    text = (directory / "manifest.json").read_text(encoding="utf-8")
    (directory / "manifest.json").write_text(text.replace("rzp_test_AccountA", "rzp_live_A1"))
    with pytest.raises(ValueError, match="test-mode key"):
        load_manifest(directory)
    live = plan("T6", 1, 4, "rzp_test_x").model_copy(update={"key_id": "rzp_live_A1"})
    with pytest.raises(RazorpayConfigError):
        checkout_page(live)


def test_build_refuses_rows_whose_settlement_is_not_processed(tmp_path: Path) -> None:
    fake = FakeRazorpay()
    directory = _seeded(tmp_path, fake)
    fake.settle()
    pull(ReconClient(fake), load_manifest(directory), directory, lambda: _today(fake), wait_s=0)
    envelope = json.loads((directory / "recon.json").read_text(encoding="utf-8"))
    envelope["items"][0]["settlement_utr"] = None
    (directory / "recon.json").write_text(json.dumps(envelope), encoding="utf-8")
    with pytest.raises(SmokeError, match="processed settlement"):
        build(directory)


def test_pull_waits_until_its_deadline_and_checks_its_arguments(tmp_path: Path) -> None:
    fake = FakeRazorpay()
    directory = _seeded(tmp_path, fake)
    manifest = load_manifest(directory)
    slept: list[float] = []
    now = [0.0]

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds
        fake.settle()

    result = pull(ReconClient(fake), manifest, directory, lambda: _today(fake), wait_s=30,
                  poll_s=60, sleep=sleep, clock=lambda: now[0], log=lambda _: None)  # fmt: skip
    assert slept == [30]
    assert result.missing == {}
    for wait, poll in ((float("inf"), 60.0), (-1.0, 60.0), (30.0, 0.0), (30.0, float("nan"))):
        with pytest.raises(ValueError, match="seconds"):
            pull(ReconClient(fake), manifest, directory, lambda: _today(fake), wait, poll)


def test_outside_rows_get_their_net_exposure_and_dispute_category(tmp_path: Path) -> None:
    fake = FakeRazorpay()
    directory = _seeded(tmp_path, fake)
    seeder = TestModeSeeder(fake)
    stranger = seeder.create_order(50_000, "OTHER-2", {})
    pay_id = fake.pay(str(stranger["id"]), capture=True)
    seeder.refund(pay_id, 50_000, "R-OTHER-2")
    fake.settle()
    pull(ReconClient(fake), load_manifest(directory), directory, lambda: _today(fake), wait_s=0)
    run = build(directory, "easy")
    orphan = next(e for e in run.truth.exceptions if e.category is ExceptionCategory.ORPHAN_PAYMENT)
    assert len(orphan.records) == 2
    assert orphan.amount_at_risk == 0

    hold = RazorpayTxn(
        entity_id="adj_Hold00000001",
        type=TxnType.ADJUSTMENT,
        credit=0,
        debit=29_900,
        amount=29_900,
        fee=0,
        tax=0,
        settlement_id="setl_Hold000001",
        settlement_utr="utrhold00000001",
        dispute_id="disp_000000001",
        created_at=datetime(2026, 12, 17, 6, tzinfo=IST),
        settled_at=datetime(2026, 12, 17, 7, tzinfo=IST),
    )
    manifest = plan("T7", 1, 4, fake.key_id)
    truth, _ = build_truth(
        manifest, [hold], list(derive_settlements([hold]).records), preset_config("easy", 4)
    )
    categories = {e.category for e in truth.exceptions}
    assert ExceptionCategory.DISPUTE_HOLD in categories
    assert ExceptionCategory.ADJUSTMENT not in categories


# -- simulated settlement ------------------------------------------------------------------------


def test_a_simulated_settlement_reconciles_and_says_so_everywhere(tmp_path: Path) -> None:
    fake = FakeRazorpay()
    directory = _seeded(tmp_path, fake)  # paid, captured and refunded; not settled
    manifest = load_manifest(directory)
    out = directory / SIMULATED_DIR
    sim = simulate(ReconClient(fake), manifest, out)
    assert not (directory / "recon.json").exists()  # the real pull's file is never written
    assert sim.settlement_id.startswith("setl_SIM")
    assert sim.utr.startswith("SIM")
    # Amounts, fees and GST are the ones Razorpay reports for each payment.
    payments = {p.id: p for p in fake.payments.values()}
    for row in sim.rows:
        if row["type"] == "payment":
            p = payments[str(row["entity_id"])]
            assert (row["amount"], row["fee"], row["tax"]) == (p.amount, p.fee, p.tax)
            assert row["credit"] == p.amount - p.fee
    assert {str(r["entity_id"]) for r in sim.rows} == set(expected_entities(manifest))
    run = build(out, "easy")
    assert run.passed
    assert run.simulated is not None
    assert run.reconciled_settlements == [sim.settlement_id]
    report = (out / "report.md").read_text(encoding="utf-8")
    assert report.splitlines()[0].endswith("PASS (SIMULATED settlement)")
    assert "> **SIMULATED settlement.**" in report
    assert "simulated; nothing to fetch" in report
    assert "real settlement" not in report
    assert main(["match", str(out)]) == 0


def test_a_real_run_report_carries_no_simulation_label(tmp_path: Path) -> None:
    fake = FakeRazorpay()
    directory = _seeded(tmp_path, fake)
    fake.settle()
    pull(ReconClient(fake), load_manifest(directory), directory, lambda: _today(fake), wait_s=0)
    run = build(directory, "easy")
    assert run.simulated is None
    assert "SIMULATED" not in (directory / "report.md").read_text(encoding="utf-8")


def test_simulated_settlement_time_is_two_working_days_later() -> None:
    def at(y: int, m: int, d: int, hour: int = 15) -> int:
        return int(datetime(y, m, d, hour, 0, tzinfo=IST).timestamp())

    assert settle_time(at(2026, 12, 18)) == at(2026, 12, 22, 10)  # Friday -> Tuesday
    assert settle_time(at(2026, 12, 16)) == at(2026, 12, 18, 10)  # Wednesday -> Friday
    assert settle_time(at(2026, 12, 19)) == at(2026, 12, 22, 10)  # Saturday -> Tuesday
    sid, utr = simulated_ids("2612180442")
    assert simulated_ids("2612180442") == (sid, utr)
    assert len(sid) == len("setl_") + 12
    assert len(utr) == 16
    assert sum(c.isdigit() for c in utr) == 13


def test_simulate_refuses_before_capture_and_into_the_run_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeRazorpay()
    manifest = plan("T2", 3, 6, fake.key_id)
    with pytest.raises(SmokeError, match="no captured payments"):
        simulate(ReconClient(fake), manifest, tmp_path / "out")
    directory = _seeded(tmp_path, fake)
    monkeypatch.setenv("RAZORPAY_KEY_ID", fake.key_id)
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "s")
    with pytest.raises(SystemExit, match="its own directory"):
        main(["razorpay", "simulate", str(directory), "--out", str(directory)])


def test_a_marker_that_is_not_a_simulation_is_refused(tmp_path: Path) -> None:
    (tmp_path / "SIMULATED.json").write_text('{"simulated": "yes"}', encoding="utf-8")
    with pytest.raises(SmokeError, match="isn't a simulation marker"):
        simulated_note(tmp_path)
