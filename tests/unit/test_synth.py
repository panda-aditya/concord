from collections import Counter
from pathlib import Path

import pytest

from concord.cli import main
from concord.models import ExceptionCategory, Loop
from concord.synth import (
    DATASET_FILES,
    PRESETS,
    clean_config,
    dataset_texts,
    fee_and_tax,
    generate,
    preset_config,
)
from concord.synth.checks import check_dataset

FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "synth"
FIXTURES = [("easy", 0, 60), ("realistic", 0, 60), ("hard", 0, 60)]


@pytest.mark.parametrize(("preset", "seed", "n"), FIXTURES)
def test_checked_in_fixtures_are_reproduced_byte_for_byte(preset: str, seed: int, n: int) -> None:
    texts = dataset_texts(generate(preset_config(preset, n), seed))
    folder = FIXTURE_ROOT / f"{preset}-s{seed}-n{n}"
    for name in DATASET_FILES:
        expected = (folder / name).read_bytes()
        assert texts[name].encode("utf-8") == expected, (
            f"{folder.name}/{name} changed; run scripts/make_fixtures.py if intentional"
        )


@pytest.mark.parametrize("preset", [*sorted(PRESETS), "clean"])
@pytest.mark.parametrize("n", [1, 7, 300])
def test_presets_are_consistent(preset: str, n: int) -> None:
    config = clean_config(n) if preset == "clean" else preset_config(preset, n)
    assert check_dataset(generate(config, seed=3)) == []


def test_clean_data_has_no_exceptions_or_duplicates() -> None:
    dataset = generate(clean_config(400), seed=11)
    assert dataset.truth.exceptions == ()
    assert dataset.truth.duplicates == ()
    assert all(s.utr is not None for s in dataset.settlements)
    assert check_dataset(dataset) == []


def test_seeds_differ() -> None:
    a = dataset_texts(generate(preset_config("realistic", 100), 1))
    b = dataset_texts(generate(preset_config("realistic", 100), 2))
    assert a["recon.json"] != b["recon.json"]


def test_noise_shows_up_with_difficulty() -> None:
    def exception_share(preset: str) -> float:
        truth = generate(preset_config(preset, 2000), seed=5).truth
        return len(truth.exceptions) / (len(truth.exceptions) + len(truth.matches))

    shares = [exception_share(p) for p in ("easy", "realistic", "hard", "adversarial")]
    assert shares == sorted(shares)


def test_hard_preset_exercises_every_mechanism() -> None:
    dataset = generate(preset_config("hard", 3000), seed=0)
    categories = Counter(e.category for e in dataset.truth.exceptions)
    for category in (
        ExceptionCategory.ORPHAN_LEDGER,
        ExceptionCategory.ORPHAN_PAYMENT,
        ExceptionCategory.PARTIAL_PAYMENT,
        ExceptionCategory.DISPUTE_HOLD,
        ExceptionCategory.ADJUSTMENT,
        ExceptionCategory.UNEXPLAINED_DEDUCTION,
        ExceptionCategory.ORPHAN_BANK_CREDIT,
    ):
        assert categories[category] > 0, category
    batched = [m for m in dataset.truth.matches if m.loop is Loop.B and len(m.members) > 2]
    assert batched
    assert dataset.truth.duplicates
    narrations = [line.narration for line in dataset.bank_lines]
    assert any(n.islower() for n in narrations)  # case churn
    ledger_receipts = {e.receipt for e in dataset.ledger_rows}
    assert any(not r.startswith("INV-") for r in ledger_receipts)  # receipt noise


@pytest.mark.parametrize(
    ("amount", "bps", "expected"),
    [
        (149900, 200, (3538, 540)),  # base 2998, GST 539.64 -> 540
        (79950, 190, (1792, 273)),  # base 1519.05 -> 1519, GST 273.42 -> 273
        (100, 150, (2, 0)),  # base 1.5 -> 2, GST 0.36 -> 0
        (0, 200, (0, 0)),
    ],
)
def test_fee_and_tax(amount: int, bps: int, expected: tuple[int, int]) -> None:
    assert fee_and_tax(amount, bps, 18) == expected


def test_check_detects_tampering() -> None:
    dataset = generate(preset_config("easy", 100), seed=0)
    first = dataset.ledger_rows[0]
    dataset.ledger_rows[0] = first.model_copy(update={"amount_due": first.amount_due + 1})
    assert any("ledger" in p and "!=" in p for p in check_dataset(dataset))


def test_cli_writes_dataset(tmp_path: Path) -> None:
    out = tmp_path / "ds"
    assert main(["make-dataset", "--preset", "easy", "--n", "50", "--out", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == sorted(DATASET_FILES)
    again = tmp_path / "again"
    assert main(["make-dataset", "--preset", "easy", "--n", "50", "--out", str(again)]) == 0
    for name in DATASET_FILES:
        assert (out / name).read_bytes() == (again / name).read_bytes()
