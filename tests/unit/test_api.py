"""The dashboard API, over a run recorded the way `concord match --db` records it."""

import dataclasses
import os
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import builders as b
import pytest
from fastapi.testclient import TestClient

from concord.api import views
from concord.api.app import create_app
from concord.api.views import format_rupees
from concord.cli import main
from concord.match import ReconInputs
from concord.match.gate import CONTROL_ACCOUNTS
from concord.models import (
    ExceptionCategory,
    Loop,
    MatchProposal,
    ProposedJournalEntry,
    RecordKind,
    RecordRef,
    Stage,
)
from concord.store import SqliteStore

FIXTURE = Path(__file__).parents[1] / "fixtures" / "synth" / "realistic-s0-n60"


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    db = tmp_path_factory.mktemp("api") / "runs.db"
    assert main(["match", str(FIXTURE), "--db", str(db), "--llm-down"]) == 0
    ((run_id, _),) = SqliteStore(db).list_runs()
    return db, run_id


@pytest.fixture
def client(recorded: tuple[Path, str], tmp_path: Path) -> Iterator[TestClient]:
    # A copy per test, so reviews written by one test don't show up in another.
    copy = tmp_path / "runs.db"
    copy.write_bytes(recorded[0].read_bytes())
    with TestClient(create_app(copy)) as c:
        yield c


@pytest.fixture
def run_id(recorded: tuple[Path, str]) -> str:
    return recorded[1]


def _floats(value: object, path: str = "$") -> list[str]:
    if isinstance(value, float):
        return [path]
    if isinstance(value, dict):
        return [p for k, v in value.items() for p in _floats(v, f"{path}.{k}")]  # type: ignore[union-attr]
    if isinstance(value, list):
        return [p for i, v in enumerate(value) for p in _floats(v, f"{path}[{i}]")]  # type: ignore[arg-type]
    return []


def test_the_overview_adds_up_and_scores_against_ground_truth(
    client: TestClient, run_id: str
) -> None:
    (summary,) = client.get("/runs").json()
    assert summary["run_id"] == run_id
    assert summary["recorded_at"] is not None

    o = client.get(f"/runs/{run_id}").json()
    assert o["records"] == sum(loop["records"] for loop in o["loops"])
    assert o["records"] == sum(o["record_counts"].values())
    assert o["records_matched"] == sum(loop["records_matched"] for loop in o["loops"])
    assert o["records_matched"] == sum(step["records"] for step in o["funnel"])
    assert o["value_at_risk"] == sum(loop["value_at_risk"] for loop in o["loops"])
    assert o["match_rate_bps"] == o["records_matched"] * 10_000 // o["records"]
    assert o["accuracy"] is not None
    assert o["accuracy"]["precision_bps"] == 10_000
    assert o["elapsed_ms"] is not None
    assert o["agent"]["provider"] == "down"  # --llm-down: the model was unreachable


def test_a_model_outage_shows_as_failed_calls_and_review_work(tmp_path: Path) -> None:
    dataset, db = tmp_path / "hard", tmp_path / "runs.db"
    assert main(["make-dataset", "--preset", "hard", "--seed", "3", "--n", "300",
                 "--out", str(dataset)]) == 0  # fmt: skip
    assert main(["match", str(dataset), "--db", str(db), "--llm-down"]) == 0
    ((run_id, _),) = SqliteStore(db).list_runs()
    with TestClient(create_app(db)) as c:
        agent = c.get(f"/runs/{run_id}").json()["agent"]
        queue = c.get(f"/runs/{run_id}/exceptions").json()
    assert agent["model_errors"] >= 1
    assert agent["auto_resolved"] == 0
    assert any("agent unavailable" in x["diagnosis"] for x in queue)


@pytest.mark.parametrize(
    ("paise", "text"),
    [
        (0, "\u20b90.00"),
        (5, "\u20b90.05"),
        (99_900, "\u20b9999.00"),
        (123_456_78, "\u20b91,23,456.78"),
        (-1_00_00_000_00, "-\u20b91,00,00,000.00"),
    ],
)
def test_event_summaries_use_indian_grouping(paise: int, text: str) -> None:
    assert format_rupees(paise) == text


def test_no_response_carries_a_float(client: TestClient, run_id: str) -> None:
    queue = client.get(f"/runs/{run_id}/exceptions").json()
    records = client.get(f"/runs/{run_id}/records").json()
    paths = ["/runs", f"/runs/{run_id}", f"/runs/{run_id}/audit", f"/runs/{run_id}/verify"]
    bodies = [client.get(p).json() for p in paths] + [queue, records]
    bodies += [
        client.get(f"/runs/{run_id}/record", params={"kind": r["kind"], "id": r["id"]}).json()
        for r in records
    ]
    assert [p for body in bodies for p in _floats(body)] == []


def test_the_queue_puts_the_most_money_first(client: TestClient, run_id: str) -> None:
    queue = client.get(f"/runs/{run_id}/exceptions").json()
    assert queue
    amounts = [x["amount_at_risk"] for x in queue]
    assert amounts == sorted(amounts, reverse=True)
    assert all(x["diagnosis"] for x in queue)


def test_every_match_balances_in_the_explorer(client: TestClient, run_id: str) -> None:
    rows = client.get(f"/runs/{run_id}/records", params={"limit": 200}).json()
    matched = [r for r in rows if r["match_id"]]
    assert matched
    for r in matched:
        detail = client.get(
            f"/runs/{run_id}/record", params={"kind": r["kind"], "id": r["id"]}
        ).json()
        match = detail["match"]
        assert match["id"] == r["match_id"]
        assert any(m["id"] == r["id"] for m in match["members"])
        assert match["arithmetic"]["unexplained"] == 0, (r, match["arithmetic"])


def test_search_finds_a_record_by_id_and_by_utr(client: TestClient, run_id: str) -> None:
    rows = client.get(f"/runs/{run_id}/records", params={"limit": 200}).json()
    bank = next(r for r in rows if r["kind"] == "bank_credit" and r["details"]["utr_extracted"])
    by_utr = client.get(f"/runs/{run_id}/records", params={"q": bank["details"]["utr_extracted"]})
    assert bank["id"] in {r["id"] for r in by_utr.json()}
    by_id = client.get(f"/runs/{run_id}/records", params={"q": bank["id"].upper()}).json()
    assert [r["id"] for r in by_id] == [bank["id"]]


def test_a_review_is_an_audit_event_and_the_chain_still_verifies(
    client: TestClient, run_id: str
) -> None:
    before = client.get(f"/runs/{run_id}").json()
    total = client.get(f"/runs/{run_id}/audit").json()["total"]
    xid = client.get(f"/runs/{run_id}/exceptions").json()[0]["id"]
    body = {"decision": "reject", "reviewer": "Asha", "note": "not ours"}
    reply = client.post(f"/runs/{run_id}/exceptions/{xid}/review", json=body)
    assert reply.status_code == 200
    assert reply.json()["review"]["decision"] == "reject"

    log = client.get(f"/runs/{run_id}/audit", params={"offset": total}).json()
    (event,) = log["events"]
    assert (event["actor"], event["action"]) == ("human", "review_decision")
    assert event["summary"] == f"Asha rejected {xid}"
    assert client.get(f"/runs/{run_id}/verify").json()["ok"] is True

    queue = client.get(f"/runs/{run_id}/exceptions").json()
    assert next(x for x in queue if x["id"] == xid)["review"]["reviewer"] == "Asha"
    after = client.get(f"/runs/{run_id}").json()
    assert after["reviewed"] == 1
    # Nothing about the run itself changes: a review moves no money and matches nothing.
    for key in ("records_matched", "value_reconciled", "value_at_risk", "accepted", "exceptions"):
        assert after[key] == before[key]


def test_bad_requests_are_refused(client: TestClient, run_id: str) -> None:
    xid = client.get(f"/runs/{run_id}/exceptions").json()[0]["id"]
    review = f"/runs/{run_id}/exceptions/{xid}/review"
    assert client.post(review, json={"decision": "maybe", "reviewer": "A"}).status_code == 422
    assert client.post(review, json={"decision": "accept", "reviewer": ""}).status_code == 422
    assert client.post(review, json={"decision": "accept", "reviewer": "   "}).status_code == 422
    missing = f"/runs/{run_id}/exceptions/XA-nope/review"
    assert client.post(missing, json={"decision": "accept", "reviewer": "A"}).status_code == 404
    assert client.get("/runs/run_0000000000000000").status_code == 404
    assert client.get("/runs/not-a-run").status_code == 422
    record = f"/runs/{run_id}/record"
    assert client.get(record, params={"kind": "ledger", "id": "nope"}).status_code == 404
    assert client.get(record, params={"kind": "nonsense", "id": "x"}).status_code == 422
    assert client.get(record, params={"kind": "ledger"}).status_code == 422
    assert client.get(f"/runs/{run_id}/audit").json()["total"] > 0
    # None of these wrote anything.
    assert client.get(f"/runs/{run_id}").json()["reviewed"] == 0


def test_a_missing_store_is_reported_not_created(tmp_path: Path) -> None:
    db = tmp_path / "nowhere.db"
    with TestClient(create_app(db)) as c:
        assert c.get("/runs").json() == []
        assert c.get("/runs/run_0000000000000000").status_code == 404
        assert c.get("/health").json()["status"] == "ok"
    assert not db.exists()


def test_without_ground_truth_precision_is_not_invented(tmp_path: Path) -> None:
    dataset = tmp_path / "data"
    dataset.mkdir()
    for name in ("ledger.csv", "recon.json", "bank.csv"):
        (dataset / name).write_bytes((FIXTURE / name).read_bytes())
    db = tmp_path / "runs.db"
    assert main(["match", str(dataset), "--db", str(db)]) == 0
    ((run_id, _),) = SqliteStore(db).list_runs()
    with TestClient(create_app(db)) as c:
        o = c.get(f"/runs/{run_id}").json()
    assert o["accuracy"] is None
    assert "ground truth" in o["accuracy_note"]
    assert o["agent"] is None


def test_run_extras_keep_the_first_recording(recorded: tuple[Path, str], tmp_path: Path) -> None:
    db = tmp_path / "runs.db"
    db.write_bytes(recorded[0].read_bytes())
    store = SqliteStore(db)
    run_id = recorded[1]
    first = store.extras(run_id)
    assert first is not None
    assert first.truth_sha256 is not None
    blobs = _blob_count(db)
    store.save_extras(run_id, datetime(2030, 1, 1, tzinfo=UTC), 1, '{"revised": true}')
    assert store.extras(run_id) == first
    with pytest.raises(KeyError):
        store.save_extras("run_0000000000000000", datetime.now(UTC), 1, '{"other": true}')
    with pytest.raises(ValueError, match="negative"):
        store.save_extras(run_id, datetime.now(UTC), -1, '{"third": true}')
    assert _blob_count(db) == blobs  # an ignored or refused recording keeps nothing


def _blob_count(db: Path) -> int:
    conn = sqlite3.connect(db)
    try:
        return int(conn.execute("SELECT COUNT(*) FROM blobs").fetchone()[0])
    finally:
        conn.close()


def _sql(db: Path, script: str) -> None:
    conn = sqlite3.connect(db)
    try:
        conn.executescript(script)
        conn.commit()
    finally:
        conn.close()


def test_a_version_2_store_gains_the_extras_table(
    tmp_path: Path, recorded: tuple[Path, str]
) -> None:
    db = tmp_path / "old.db"
    db.write_bytes(recorded[0].read_bytes())
    _sql(db, "DROP TABLE run_extras; UPDATE meta SET value = '2' WHERE key = 'schema_version';")
    before = db.read_bytes()
    with TestClient(create_app(db)) as c:
        o = c.get(f"/runs/{recorded[1]}").json()
        assert c.get("/runs").status_code == 200
        assert c.get(f"/runs/{recorded[1]}/exceptions").status_code == 200
        assert c.get(f"/runs/{recorded[1]}/verify").json()["ok"] is True
    assert o["elapsed_ms"] is None
    assert o["records_per_second"] is None
    assert o["accuracy"] is None
    assert db.read_bytes() == before  # viewing an older store never upgrades it
    store = SqliteStore(db)  # a writer does
    assert store.extras(recorded[1]) is None
    assert db.read_bytes() != before


def test_a_file_that_is_not_a_concord_store_is_left_alone(tmp_path: Path) -> None:
    db = tmp_path / "other.db"
    _sql(db, "CREATE TABLE notes (body TEXT); INSERT INTO notes VALUES ('mine');")
    before = db.read_bytes()
    with TestClient(create_app(db)) as c:
        assert c.get("/runs").json() == []
        response = c.get("/runs/run_0000000000000000")
        assert response.status_code == 404
        assert "not a Concord results store" in response.json()["detail"]
    assert db.read_bytes() == before


def test_verify_reports_a_damaged_result_instead_of_failing(
    client: TestClient, run_id: str, tmp_path: Path
) -> None:
    db = tmp_path / "runs.db"  # the client's copy
    _sql(db, f"UPDATE runs SET result_json = '{{broken' WHERE run_id = '{run_id}';")
    response = client.get(f"/runs/{run_id}/verify")
    assert response.status_code == 200
    report = response.json()
    assert report["ok"] is False
    assert any("can't be read" in p for p in report["problems"])
    assert client.get("/runs/run_0000000000000000/verify").status_code == 404


def test_a_store_replaced_in_place_is_read_afresh(
    recorded: tuple[Path, str], tmp_path: Path
) -> None:
    # Same path, same run id, same modification time: only the contents differ.
    db, run_id = tmp_path / "runs.db", recorded[1]
    db.write_bytes(recorded[0].read_bytes())
    with TestClient(create_app(db)) as c:
        assert c.get(f"/runs/{run_id}").json()["accuracy"] is not None
        stamp = db.stat()
        replacement = tmp_path / "replacement.db"
        replacement.write_bytes(recorded[0].read_bytes())
        _sql(replacement, f"UPDATE run_extras SET truth_sha256 = NULL WHERE run_id = '{run_id}';")
        db.write_bytes(replacement.read_bytes())
        os.utime(db, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        assert c.get(f"/runs/{run_id}").json()["accuracy"] is None


def test_serve_refuses_a_store_that_does_not_exist(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="doesn't exist"):
        main(["serve", "--db", str(tmp_path / "missing.db")])


def _loaded(recorded: tuple[Path, str], inputs: ReconInputs) -> views.LoadedRun:
    return dataclasses.replace(views.load_run(recorded[0], recorded[1]), inputs=inputs)


def _entry(debit: str, credit: str, amount: int) -> ProposedJournalEntry:
    return ProposedJournalEntry(
        debit_account=debit,
        credit_account=credit,
        amount=amount,
        memo="test",
        category=ExceptionCategory.UNEXPLAINED_DEDUCTION,
    )


def test_journal_entries_count_with_their_direction(recorded: tuple[Path, str]) -> None:
    # A 100-paise shortfall: the settlement says 10,000 but the bank received 9,900.
    run = _loaded(recorded, b.inputs(settlements=(b.settlement("setl_X", 10_000, utr=None),),
                                     bank=(b.credit("bnk_X", 9_900),)))  # fmt: skip
    control = CONTROL_ACCOUNTS[Loop.B]

    def proposal(*entries: ProposedJournalEntry) -> MatchProposal:
        return MatchProposal(
            id="m_test",
            loop=Loop.B,
            members=(RecordRef(kind=RecordKind.SETTLEMENT, id="setl_X"),
                     RecordRef(kind=RecordKind.BANK_CREDIT, id="bnk_X")),
            stage=Stage.S3,
            rule="test",
            confidence_bps=9_000,
            delta=100,
            journal_entries=entries,
        )  # fmt: skip

    split = views.arithmetic(run, proposal(_entry("Bank charges", control, 150),
                                           _entry(control, "Suspense", 50)))  # fmt: skip
    assert (split.difference, split.journal_total, split.unexplained) == (100, 100, 0)
    wrong_way = views.arithmetic(run, proposal(_entry(control, "Bank charges", 100)))
    assert (wrong_way.difference, wrong_way.journal_total, wrong_way.unexplained) == (
        100,
        -100,
        200,
    )
    elsewhere = views.arithmetic(run, proposal(_entry("Bank charges", "Suspense", 100)))
    assert (elsewhere.journal_total, elsewhere.unexplained) == (0, 100)


def test_a_refund_shows_as_money_out_even_when_its_columns_are_wrong(
    recorded: tuple[Path, str],
) -> None:
    pay = b.payment("pay_X", 500, order_id="order_X", receipt="INV-X")
    broken = b.refund("rfnd_X", 500, pay, when=b.at(days=1)).model_copy(update={"debit": 0})
    run = _loaded(recorded, b.inputs(txns=(pay, broken)))
    view = views.record_view(run, RecordRef(kind=RecordKind.RAZORPAY_TXN, id="rfnd_X"))
    assert view.amount == -500


def test_search_finds_a_payment_by_its_own_receipt(recorded: tuple[Path, str]) -> None:
    pay = b.payment("pay_X", 500, order_id="order_X", receipt="INV-ORPHAN-9")
    run = _loaded(recorded, b.inputs(txns=(pay,)))
    assert [r.id for r in views.search_records(run, "inv-orphan-9", 10)] == ["pay_X"]
    assert [r.id for r in views.search_records(run, "order_x", 10)] == ["pay_X"]


def test_records_with_slashes_and_dots_in_their_ids_open(tmp_path: Path) -> None:
    dataset, db = tmp_path / "data", tmp_path / "runs.db"
    dataset.mkdir()
    for name in ("recon.json", "bank.csv"):
        (dataset / name).write_bytes((FIXTURE / name).read_bytes())
    ledger = (FIXTURE / "ledger.csv").read_text(encoding="utf-8")
    ledger = ledger.replace("L-000001,", "INV/2026/17,").replace("L-000002,", "..,")
    (dataset / "ledger.csv").write_text(ledger, encoding="utf-8", newline="")
    assert main(["match", str(dataset), "--db", str(db)]) == 0
    ((run_id, _),) = SqliteStore(db).list_runs()
    with TestClient(create_app(db)) as c:
        for record_id in ("INV/2026/17", ".."):
            response = c.get(f"/runs/{run_id}/record", params={"kind": "ledger", "id": record_id})
            assert response.status_code == 200, response.text
            assert response.json()["record"]["id"] == record_id
