"""Generate a synthetic dataset: `uv run python scripts/make_dataset.py --preset hard --n 5000`.

A thin wrapper over `concord make-dataset`.
"""

import sys

from concord.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["make-dataset", *sys.argv[1:]]))
