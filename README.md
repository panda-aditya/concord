# Concord

An AI finance controller that closes the payment-reconciliation loop for an Indian merchant on Razorpay: internal ledger ↔ Razorpay settlements ↔ bank statement.

> Deterministic matching does the 90% that's arithmetic. A bounded AI agent handles the messy 10%, and it can't make up a match, because every proposal has to pass the books.

Built for the Razorpay AI Buildathon, Track 04 (AI Finance Controller). **Status: Phase 3 (deterministic matcher, invariant gate and results store).**

## What it does

- Ingests the merchant's ledger, Razorpay settlement recon rows and the bank statement.
- Matches them with a deterministic pipeline (exact keys → fee/GST/refund rules → subset-sum for batched credits), gated by invariants that every accepted match must satisfy.
- Hands the residue to a bounded agent with read-only tools, which proposes resolutions that must pass the same gate.
- Leaves a short, prioritised exception queue, each with a plain-English diagnosis and a proposed resolution.
- Records every decision in a hash-chained audit log that can be replayed byte for byte.

## Out of scope

- Moving money, issuing refunds or writing back to Razorpay. Concord is read-only.
- GST filing and double-entry posting. Journal entries are proposed as JSON only.
- Multi-currency (INR only) and live-mode keys (test mode and synthetic data only).

## Quick start

Requires [uv](https://docs.astral.sh/uv/) and Node.js 24.

```bash
uv sync
uv run pytest
uv run concord make-dataset --preset realistic --n 5000   # writes data/realistic-s0-n5000/
uv run concord match data/realistic-s0-n5000 --db data/concord.db   # match, score against truth.json, store
uv run uvicorn concord.api.app:app --reload   # http://localhost:8000/health

cd web
npm ci
npm run dev                                   # http://localhost:3000
```

## Docs

- [Plan](docs/PLAN.md): scope, phases and acceptance criteria
- [Architecture](docs/ARCHITECTURE.md)
- [Domain primer](docs/DOMAIN.md): money flow, Razorpay recon schema, identities
- [Evaluation](docs/EVAL.md): metrics and protocol
- [Decisions](docs/DECISIONS.md)
- [Conventions](docs/CONVENTIONS.md)

## License

[MIT](LICENSE)
