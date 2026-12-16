# Evaluation

How Concord's numbers are measured. The synthetic generator emits ground truth (`truth.json`) alongside the three sources, so accuracy is measured, not estimated.

## Ground truth

`truth.json` for a dataset (model: `concord.synth.truth.Truth`) contains:

- `meta`: preset, seed, number of orders, generator version, config hash and the snapshot day (`as_of`) the exports were taken on.
- `matches`: groups of records that truly belong together and balance to the paise. Loop A groups hold one ledger entry and its recon rows (payments, refunds, dispute hold and release). Loop B groups hold one or more settlements and the bank credit that paid them out.
- `exceptions`: records that must **not** be auto-matched as reconciled, each with its loop, category (see `docs/DOMAIN.md`), the ₹ at risk in paise and a note. Auto-matching any of them as reconciled is a false positive.
- `duplicates`: duplicated export rows, with the 0-based row positions of the copy and the original (a ledger or recon copy has the same id as its original). Ingest must drop them; matching one is a false positive.

Every record in the files belongs to exactly one match or exception per loop. `concord.synth.checks.check_dataset` verifies this, and that every true match balances, by reading the files through the real ingest adapters.

What counts as a match and what counts as an exception (ADR-014):

| Case | Truth |
|---|---|
| Full payment, split payments | match |
| Partial refund or full refund, booked in the ledger | match (ledger amount is net of refunds) |
| Dispute won (hold and release) | match |
| Batched bank credit, missing or garbled UTR, date lag | match (hard, but the arithmetic is exact) |
| Unpaid ledger entry, payment with no ledger entry | `orphan_ledger`, `orphan_payment` |
| Partly paid order | `partial_payment` |
| Dispute lost | `dispute_hold` |
| Razorpay adjustment with no ledger counterpart | `adjustment` |
| Bank credit short of its settlements | `unexplained_deduction` |
| Bank credit with no settlement | `orphan_bank_credit` |
| Settlement not processed by the snapshot day, credit still in transit, or a negative carry | `unsettled` |

## Datasets

`uv run concord make-dataset --preset realistic --seed 0 --n 5000` writes `ledger.csv`, `recon.json`, `bank.csv`, `truth.json` and `config.json` to `data/<preset>-s<seed>-n<n>/`. A dataset is fully defined by `(preset, seed, n)` and the generator version; regenerating gives byte-identical files. Small `easy`, `realistic` and `hard` fixtures (60 orders, seed 0) are checked in under `tests/fixtures/synth/`; a test fails if the generator's output for them changes, and `scripts/make_fixtures.py` regenerates them after an intended change.

| Preset | Orders/day | Batching | UTR missing / garbled | Receipt mismatch | Orphans | Duplicates |
|---|---|---|---|---|---|---|
| easy | 12 | 0 | 0 / 0 | 0 | 1% | 0 |
| realistic | 12 | 10% | 5% / 3% | 5% | 2% | 1% |
| hard | 12 | 30% | 15% / 10% | 15% | 5% | 3% |
| adversarial | 12 | 50% | 35% / 20% | 30% | 10% | 5% |

See `concord/synth/config.py` for every knob.

## Definitions

A proposal is **exactly correct** when its member set equals a ground-truth group. Partial overlap counts as wrong.

| Metric | Definition |
|---|---|
| Match precision | exactly-correct accepted matches ÷ accepted matches |
| Match recall | ground-truth groups accepted exactly ÷ ground-truth groups |
| Match rate | records reconciled automatically ÷ all records (the Track 04 headline), per source and overall |
| Exception precision / recall | over records flagged as exceptions vs true exceptions, overall and per category |
| Category accuracy | for true exceptions, the fraction whose assigned category is correct |
| Throughput | records per second, end to end and per stage, with the machine stated |
| Human workload | exceptions per 1,000 records; review queue size |
| Unsafe accepts | auto-accepted Loop B matches where more than one subset of settlements fits the credit, counted even when the pick is right. Ambiguity is computed with a fixed window owned by the eval (not the matcher's own settings), so narrowing the matcher's window can't make it look safer |
| Agent false-accept rate | agent auto-resolutions that passed the gate but are wrong ÷ agent auto-resolutions |
| Gate rejects | agent proposals blocked by the gate (count and by reason) |
| Budget exhaustion | exceptions ending `UNRESOLVED` because a budget ran out |
| Mean steps | mean agent steps per exception |
| Value | ₹ reconciled automatically vs ₹ left in exceptions (computed in paise, shown in ₹) |

Every metric is reported per loop, per difficulty preset and per seed, with mean and min across seeds.

## Experiments

1. **Ablation:** S1 only → +S2 → +S3 → +agent. Shows what each layer buys.
2. **Noise sweep:** one knob at a time from 0 to its adversarial value, others at `realistic`. Plots match rate and precision.
3. **Scale:** throughput at 1k / 10k / 100k records.
4. **Held-out:** thresholds tuned on seeds 0–9 only; reported on seeds 100–119, which are never used for tuning.
5. **Real-data smoke test:** one real Razorpay test-mode settlement through the same pipeline (Phase 7).

## Protocol

- A run is reproducible from `(preset, seed, N, config, code version)`; the report header lists all five.
- Thresholds and policy settings are frozen in a config file before running held-out seeds. Changing them after seeing held-out numbers invalidates that report.
- Throughput is measured with the laptop otherwise idle; the report states CPU, RAM and OS.
- LLM responses are cached; the report states how many were cache hits vs fresh calls and which model produced them.

## Report

`reports/<run_id>/report.md` plus `report.json`:

1. Header: run id, dataset parameters, config hash, code version, machine.
2. Headline table: match rate, precision, recall, throughput, false-accept rate, ₹ reconciled.
3. Funnel: records consumed at each stage.
4. Per-category exception table.
5. **Unresolved exceptions table:** every unresolved or needs-review exception with its category, ₹ at risk and diagnosis. Always included, never truncated silently (if long, the full list goes to the JSON and the markdown says how many are omitted).
6. Failures: every wrong accepted match, with its members and the ground-truth group it should have been.

## CI regression gate

From Phase 4, CI runs a small eval (`realistic`, a few fixed seeds, small N) and compares with the committed baseline. The build fails if precision or match rate falls by more than 1 percentage point.

## Phase 3 results

Deterministic stages only (no agent). Each preset is 10 seeds (0–9) of 2,000 orders. Precision and recall are over ground-truth groups; match rate and the ceiling are over records (`concord.eval.score`, ADR-019). The ceiling is the share of records that belong to a true match; everything else is a true exception. Timed on a laptop with an AMD Ryzen 9 8945HS (16 threads) and 16 GB RAM, Windows 11, Python 3.12; time per run is the matcher alone, single-threaded.

| Preset | Precision | Recall | Match rate (mean / min) | Ceiling | Wrong accepts | S1 only | S1+S2 | Time per run |
|---|---|---|---|---|---|---|---|---|
| easy | 100.00% | 100.00% | 98.93% / 98.76% | 98.93% | 0 | 92.03% | 98.93% | 0.52 s |
| realistic | 100.00% | 99.83% | 96.32% / 95.79% | 96.47% | 0 | 81.29% | 95.51% | 0.67 s |
| hard | 100.00% | 98.68% | 90.71% / 89.82% | 91.87% | 0 | 62.03% | 89.13% | 1.13 s |
| adversarial | 99.99% | 94.39% | 80.23% / 79.61% | 84.82% | 1 | 39.88% | 78.03% | 2.86 s |

The match rate column runs all three stages. The S1-only and S1+S2 columns are the match rate with the later stages switched off, so S3's contribution is the difference between S1+S2 and the full match rate.

- **Phase 3 target met:** on `easy`, precision is 1.0 and match rate is at least 98% on every seed. `tests/integration/test_match_pipeline.py` checks seeds 0–2.
- **The one wrong accept** is the known Loop A residual risk (ADR-016): `adversarial` seed 3, an unpaid entry and an unbooked payment whose receipts are one digit apart.
- **The gate rejected nothing** in any run. The deterministic stages only propose what already balances; the gate is there for the agent in Phase 5, and a property test asserts zero rejects.
- These numbers are from tuning seeds. Held-out seeds (100–119) are reserved for the Phase 4 report.

## Targets (from the plan)

| Phase | Target |
|---|---|
| 3 | `easy`: precision 1.0, match rate ≥ 98% |
| 5 | `hard`: agent raises match rate over S1–S3 with false-accept rate ≤ 0.5% on held-out seeds |
