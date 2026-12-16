"""Regenerate the small synthetic fixtures in tests/fixtures/synth/.

Run after an intentional generator change; tests/unit/test_synth.py fails until you do.
"""

from pathlib import Path

from concord.synth import generate, preset_config, write_dataset

FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "synth"
FIXTURES = (("easy", 0, 60), ("realistic", 0, 60), ("hard", 0, 60))


def main() -> None:
    for preset, seed, n in FIXTURES:
        out = FIXTURE_ROOT / f"{preset}-s{seed}-n{n}"
        write_dataset(generate(preset_config(preset, n), seed), out)
        print(out.relative_to(FIXTURE_ROOT.parents[1]).as_posix())


if __name__ == "__main__":
    main()
