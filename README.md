# Concord

An AI finance controller that closes the payment-reconciliation loop for an Indian merchant on Razorpay: internal ledger ↔ Razorpay settlements ↔ bank statement.

> Deterministic matching does the 90% that's arithmetic. A bounded AI agent handles the messy 10%, and it can't make up a match, because every proposal has to pass the books.

Built for the Razorpay AI Buildathon, Track 04 (AI Finance Controller). **Status: Phase 8 (dashboard and demo). Phase 7 (Razorpay test-mode run) is built and tested offline; the live run needs test keys.**

## What it does

- Ingests the merchant's ledger, Razorpay settlement recon rows and the bank statement.
- Matches them with a deterministic pipeline (exact keys → fee/GST/refund rules → subset-sum for batched credits), gated by invariants that every accepted match must satisfy.
- Hands the residue to a bounded agent with read-only tools, which proposes resolutions that must pass the same gate.
- Leaves a short, prioritised exception queue, each with a plain-English diagnosis and a proposed resolution.
- Records every decision in a hash-chained audit log that can be replayed byte for byte.

## Dashboard

Four server-rendered screens over a run recorded in the results store. Accept and reject write an audit event and nothing else.

| Run overview | Exception queue |
|---|---|
| ![Run overview: match rate, precision, money reconciled vs in exceptions, throughput and the stage funnel](docs/images/dashboard-overview.jpg) | ![Exception queue sorted by money at risk, with diagnoses and accept/reject](docs/images/dashboard-exceptions.jpg) |
| **Match explorer** | **Audit timeline** |
| ![Match explorer: a bank credit paid by four settlements, with the rule, records and arithmetic](docs/images/dashboard-explorer.jpg) | ![Audit timeline with a verified hash chain](docs/images/dashboard-audit.jpg) |

The run shown is a `hard` month with the model server down: the agent's cases went to review marked "agent unavailable", and the deterministic matches are unaffected.

## Results so far

The table is the deterministic stages alone, on 20 held-out synthetic datasets per difficulty preset, 2,000 orders each. Ground truth comes from the generator, so these are measured, not estimated. Full report: [docs/results/phase-4-heldout.md](docs/results/phase-4-heldout.md); method: [docs/EVAL.md](docs/EVAL.md).

| Preset | Precision | Match rate | Ceiling | Wrong accepts | Unsafe accepts | Records / s |
|---|---|---|---|---|---|---|
| easy | 100.00% | 98.98% | 98.98% | 0 | 0 | 10,243 |
| realistic | 100.00% | 96.30% | 96.41% | 0 | 2 | 8,280 |
| hard | 99.99% | 90.67% | 91.83% | 1 | 10 | 5,390 |
| adversarial | 99.99% | 80.39% | 84.97% | 2 | 35 | 2,444 |

The ceiling is the share of records that truly belong to a match; everything above it is a genuine exception that should go to a person. An unsafe accept is a bank credit that more than one set of settlements could pay, accepted anyway; the matcher's pick was right in all 47, but how far a near-miss UTR or an earlier match should narrow the candidates is an open decision (ADR-021). The gap between match rate and ceiling is what the agent is for.

With the controller agent (a local 9B model through Ollama, behind the same gate; ADR-022), on the same held-out datasets:

| Preset | Match rate, S1–S3 | Match rate, + agent | Ceiling | Agent auto-resolutions | Agent false accepts |
|---|---|---|---|---|---|
| easy | 98.98% | 98.98% | 98.98% | 0 | 0 |
| realistic | 96.30% | 96.39% | 96.41% | 38 | 0 |
| hard | 90.67% | **91.58%** | 91.83% | 380 | 1 (0.26%) |
| adversarial | 80.39% | **83.82%** | 84.97% | 1,379 | 1 (0.07%) |

The model only ever confirms or vetoes a pairing the deterministic evidence found; it can't accept anything on its own say-so, and when it's down the run completes with the matcher's results. Full report: [docs/results/phase-5-heldout.md](docs/results/phase-5-heldout.md); discussion, including the one case behind both false accepts: [docs/EVAL.md](docs/EVAL.md#phase-5-results-agent-held-out-seeds).

## Out of scope

- Moving money, issuing refunds or writing back to Razorpay. Concord is read-only.
- GST filing and double-entry posting. Journal entries are proposed as JSON only.
- Multi-currency (INR only) and live-mode keys (test mode and synthetic data only).

## Quick start

Requires [uv](https://docs.astral.sh/uv/) and Node.js 24.

```bash
scripts/demo.sh   # install, generate two months, reconcile, verify, then serve http://127.0.0.1:3000
```

Or step by step:

```bash
uv sync
uv run pytest
uv run concord make-dataset --preset realistic --n 5000   # writes data/realistic-s0-n5000/
uv run concord match data/realistic-s0-n5000 --db data/concord.db   # match, score against truth.json, store
uv run concord replay <run_id> --db data/concord.db   # rebuild the run from its audit log, byte for byte
uv run concord verify <run_id> --db data/concord.db   # check the audit hash chain only
uv run concord eval --seeds 100-104 --n 2000   # full report in reports/<id>/report.md
uv run concord eval-baseline                  # the CI regression gate
uv run concord serve --db data/concord.db    # the dashboard API on http://127.0.0.1:8000

# Razorpay test mode (needs rzp_test_ keys in .env; see .env.example and ADR-024)
uv run concord razorpay seed --orders 6           # test orders; prints the run directory
uv run concord razorpay checkout <run dir>        # pay them on http://127.0.0.1:8765 (test methods)
uv run concord razorpay capture <run dir>         # capture, then issue the planned refunds
uv run concord razorpay pull <run dir>            # wait for the settlement, fetch its recon rows
uv run concord razorpay build <run dir>           # ledger, bank, truth; run the pipeline; report.md

cd web
npm ci
npm run dev                                   # the dashboard on http://127.0.0.1:3000 (this machine only)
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
