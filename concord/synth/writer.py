"""Write a generated dataset to disk, byte for byte reproducibly."""

import json
from pathlib import Path

from concord.ingest import format_bank_csv, format_ledger_csv, format_recon_json
from concord.synth.generator import SynthDataset

DATASET_FILES = ("ledger.csv", "recon.json", "bank.csv", "truth.json", "config.json")


def dataset_texts(dataset: SynthDataset) -> dict[str, str]:
    """The file name -> contents mapping for a dataset."""
    config = dataset.config.model_dump(mode="json")
    return {
        "ledger.csv": format_ledger_csv(dataset.ledger_rows),
        "recon.json": format_recon_json(dataset.recon_rows),
        "bank.csv": format_bank_csv(dataset.bank_lines),
        "truth.json": dataset.truth.model_dump_json(indent=2) + "\n",
        "config.json": json.dumps(
            {"seed": dataset.seed, "config": config}, indent=2, sort_keys=True
        )
        + "\n",
    }


def write_dataset(dataset: SynthDataset, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, text in dataset_texts(dataset).items():
        path = out_dir / name
        path.write_text(text, encoding="utf-8", newline="")
        written.append(path)
    return written
