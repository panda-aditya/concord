"""Seed a Razorpay test-mode account and smoke-run Concord on it.

A thin wrapper over `concord razorpay ...`, for example:

    uv run python scripts/seed_razorpay.py seed --orders 6
    uv run python scripts/seed_razorpay.py capture .concord/razorpay/<tag>

Needs test-mode keys in `.env` (see `.env.example`); any other key is refused.
"""

import sys

from concord.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["razorpay", *sys.argv[1:]]))
