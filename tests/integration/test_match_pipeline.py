"""The matcher end to end: fixture datasets, the Phase 3 acceptance targets, CLI and store."""

import json
import shutil
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from builders import ledger, payment

from concord.cli import main
from concord.eval.score import score
from concord.ingest import BankLine, format_bank_csv, format_ledger_csv, format_recon_json
from concord.match import ReconInputs, inputs_from_texts, load_inputs, run_matcher
from concord.models import ExceptionCategory, RecordKind, RecordRef
from concord.store import SqliteStore
from concord.synth import dataset_texts, generate, preset_config
from concord.synth.truth import Truth

FIXTURES = Path(__file__).parent.parent / "fixtures" / "synth"


@pytest.mark.parametrize("name", ["easy-s0-n60", "realistic-s0-n60", "hard-s0-n60"])
def test_fixture_datasets_have_no_wrong_matches(name: str) -> None:
    directory = FIXTURES / name
    result = run_matcher(load_inputs(directory))
    truth = Truth.model_validate_json((directory / "truth.json").read_text(encoding="utf-8"))
    s = score(result, truth)
    assert s.wrong_matches == ()
    assert s.precision_bps == 10_000


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_phase3_acceptance_on_easy(seed: int) -> None:
    """docs/PLAN.md §13, Phase 3: on `easy`, precision 1.0 and match rate >= 98%."""
    dataset = generate(preset_config("easy", 2000), seed)
    texts = dataset_texts(dataset)
    inputs = inputs_from_texts(texts["ledger.csv"], texts["recon.json"], texts["bank.csv"])
    s = score(run_matcher(inputs), dataset.truth)
    assert s.precision_bps == 10_000
    assert s.match_rate_bps >= 9_800
    assert s.recall_bps == 10_000


@pytest.mark.parametrize("preset", ["realistic", "hard"])
def test_noisier_presets_stay_precise(preset: str) -> None:
    for seed in range(3):
        dataset = generate(preset_config(preset, 1000), seed)
        texts = dataset_texts(dataset)
        inputs = inputs_from_texts(texts["ledger.csv"], texts["recon.json"], texts["bank.csv"])
        assert score(run_matcher(inputs), dataset.truth).wrong_matches == ()


def test_cli_match_saves_to_the_store(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = tmp_path / "concord.db"
    out = tmp_path / "result.json"
    directory = FIXTURES / "easy-s0-n60"
    assert main(["match", str(directory), "--db", str(db), "--json", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "overall: precision 100.00%" in printed

    run_id = json.loads(out.read_text(encoding="utf-8"))["run_id"]
    store = SqliteStore(db)
    assert store.list_runs() == [(run_id, "easy-s0-n60")]
    stored = store.load_run(run_id)
    assert stored == run_matcher(load_inputs(directory))
    first = stored.accepted[0]
    member = first.members[0]
    assert store.match_for(run_id, member.kind.value, member.id) == first.id

    # Saving the same run again is a no-op; the CLI is repeatable.
    assert main(["match", str(directory), "--db", str(db)]) == 0
    assert len(store.list_runs()) == 1


def test_store_refuses_to_overwrite_a_run_with_different_content(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "concord.db")
    result = run_matcher(load_inputs(FIXTURES / "easy-s0-n60"))
    store.save_run(result)
    tampered = result.model_copy(update={"accepted": result.accepted[1:]})
    with pytest.raises(ValueError, match="different content"):
        store.save_run(tampered)
    with pytest.raises(KeyError):
        store.load_run("run_missing")


def test_cli_rejects_bad_stages() -> None:
    with pytest.raises(SystemExit, match="--stages"):
        main(["match", str(FIXTURES / "easy-s0-n60"), "--stages", "S4"])


def test_conflicting_duplicate_rows_from_ingest_are_held_back() -> None:
    directory = FIXTURES / "easy-s0-n60"
    recon = json.loads((directory / "recon.json").read_text(encoding="utf-8"))
    items = recon["items"]
    twin = next(i for i in items if i["type"] == "payment")
    changed = {**twin, "amount": twin["amount"] + 100}
    recon["items"] = [*items, changed]
    data = inputs_from_texts(
        (directory / "ledger.csv").read_text(encoding="utf-8"),
        json.dumps(recon),
        (directory / "bank.csv").read_text(encoding="utf-8"),
    )
    held = RecordRef(kind=RecordKind.RAZORPAY_TXN, id=twin["entity_id"])
    assert held in data.conflicts
    result = run_matcher(data)
    assert all(held not in p.members for p in result.accepted)
    assert any(
        x.category is ExceptionCategory.DUPLICATE and held in x.records for x in result.exceptions
    )


def test_fingerprint_covers_raw_fields_and_ignores_record_order() -> None:
    data = load_inputs(FIXTURES / "easy-s0-n60")
    reordered = ReconInputs(
        ledger=data.ledger[::-1],
        txns=data.txns[::-1],
        settlements=data.settlements[::-1],
        bank=data.bank[::-1],
    )
    assert reordered.fingerprint() == data.fingerprint()
    first = data.txns[0]
    edited = first.model_copy(update={"raw": {**first.raw, "description": "edited"}})
    changed = ReconInputs(
        ledger=data.ledger,
        txns=(edited, *data.txns[1:]),
        settlements=data.settlements,
        bank=data.bank,
    )
    assert changed.fingerprint() != data.fingerprint()


def test_cli_refuses_to_write_over_its_own_outputs_or_inputs(tmp_path: Path) -> None:
    directory = FIXTURES / "easy-s0-n60"
    same = tmp_path / "out.db"
    with pytest.raises(SystemExit, match="different files"):
        main(["match", str(directory), "--db", str(same), "--json", str(same)])
    for name in ("recon.json", "truth.json", "config.json"):
        with pytest.raises(SystemExit, match="dataset's files"):
            main(["match", str(directory), "--json", str(directory / name)])
    assert not same.exists()


def test_cli_refuses_a_hard_link_to_a_dataset_file(tmp_path: Path) -> None:
    directory = tmp_path / "data"
    shutil.copytree(FIXTURES / "easy-s0-n60", directory)
    link = tmp_path / "out.json"
    link.hardlink_to(directory / "truth.json")
    before = (directory / "truth.json").read_bytes()
    with pytest.raises(SystemExit, match="dataset's files"):
        main(["match", str(directory), "--json", str(link)])
    assert (directory / "truth.json").read_bytes() == before


def test_settlement_named_by_a_dropped_conflicting_copy_is_held_back() -> None:
    """Two copies of pay_1 name setl_A and setl_B. Ingest keeps the setl_A copy, so setl_B
    is derived from pay_2 alone and looks clean, but its total may be missing pay_1."""
    pay_1 = payment("pay_1", 100_00, order_id="order_1", receipt="INV-1", settlement="setl_A")
    pay_1b = payment(
        "pay_1",
        100_00,
        order_id="order_1",
        receipt="INV-1",
        settlement="setl_B",
        utr="1793771214BBBBBB",
    )
    pay_2 = payment(
        "pay_2", 50_00, order_id="order_2", receipt="INV-2", settlement="setl_B",
        utr="1793771214BBBBBB",
    )  # fmt: skip
    day = pay_2.settled_at
    assert day is not None
    bank = format_bank_csv(
        [
            BankLine(
                txn_date=day.date(),
                value_date=day.date(),
                narration="NEFT-1793771214BBBBBB-RAZORPAY SOFTWARE",
                ref_no="",
                credit=pay_2.credit,
                debit=0,
                balance=pay_2.credit,
            )
        ]
    )
    data = inputs_from_texts(format_ledger_csv([]), format_recon_json([pay_1, pay_1b, pay_2]), bank)
    setl_b = RecordRef(kind=RecordKind.SETTLEMENT, id="setl_B")
    assert setl_b in data.quarantined
    assert all(setl_b not in p.members for p in run_matcher(data).accepted)


def test_ingest_issues_are_kept_on_the_run_and_in_its_id() -> None:
    directory = FIXTURES / "easy-s0-n60"
    ledger_csv, recon_json, bank_csv = (
        (directory / n).read_text(encoding="utf-8")
        for n in ("ledger.csv", "recon.json", "bank.csv")
    )
    clean = run_matcher(inputs_from_texts(ledger_csv, recon_json, bank_csv))
    zero_credit = "16/12/2026,16/12/2026,X,,,0.00,1\n"
    noisy = run_matcher(inputs_from_texts(ledger_csv, recon_json, bank_csv + zero_credit))
    assert clean.ingest_issues == ()
    assert len(noisy.ingest_issues) == 1
    assert noisy.run_id != clean.run_id


def test_fingerprint_keeps_conflict_ids_apart() -> None:
    entries = tuple(ledger(i, "INV-1", 1_00) for i in ("a", "b", "a\nledger:b"))

    def held(*ids: str) -> ReconInputs:
        refs = frozenset(RecordRef(kind=RecordKind.LEDGER, id=i) for i in ids)
        return ReconInputs(ledger=entries, txns=(), settlements=(), bank=(), conflicts=refs)

    assert held("a", "b").fingerprint() != held("a\nledger:b").fingerprint()


def test_opening_a_store_does_not_wait_on_another_writer(tmp_path: Path) -> None:
    db = tmp_path / "concord.db"
    SqliteStore(db)
    writer = sqlite3.connect(db, isolation_level=None)
    try:
        writer.execute("BEGIN IMMEDIATE")
        started = time.monotonic()
        assert SqliteStore(db).list_runs() == []
        assert time.monotonic() - started < 5
    finally:
        writer.execute("ROLLBACK")
        writer.close()


def test_concurrent_identical_saves_both_succeed(tmp_path: Path) -> None:
    db = tmp_path / "concord.db"
    result = run_matcher(load_inputs(FIXTURES / "easy-s0-n60"))
    errors: list[BaseException] = []

    def save() -> None:
        try:
            SqliteStore(db).save_run(result)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=save) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert SqliteStore(db).list_runs() == [(result.run_id, "")]


@pytest.mark.parametrize("path", [":memory:", ""])
def test_store_rejects_paths_that_are_not_files(path: str) -> None:
    with pytest.raises(ValueError, match="file path"):
        SqliteStore(path)
