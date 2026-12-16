"""The matcher end to end: fixture datasets, the Phase 3 acceptance targets, CLI and store."""

import json
import threading
from pathlib import Path

import pytest

from concord.cli import main
from concord.eval.score import score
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
    with pytest.raises(SystemExit, match="input files"):
        main(["match", str(directory), "--json", str(directory / "recon.json")])
    assert not same.exists()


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
