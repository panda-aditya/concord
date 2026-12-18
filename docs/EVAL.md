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
| Match rate | records reconciled automatically ÷ all records (the Track 04 headline), per loop and overall |
| Exception precision / recall | over records: flagged records that are true exceptions ÷ flagged records, and flagged true exceptions ÷ true exceptions; overall, per loop and per category. A record is flagged if it's in any exception |
| Category accuracy | flagged true exceptions whose every assigned category is the true one ÷ flagged true exceptions (strict: a record in two clusters with different categories isn't right) |
| Throughput | records per second end to end (ingest plus all stages, one core), and matcher time for each cumulative ablation step, with the machine stated |
| Human workload | exceptions per 1,000 records; review queue size |
| Unsafe accepts | auto-accepted Loop B matches where more than one subset of settlements fits the credit, counted even when the pick is right. Ambiguity is computed by the eval (`concord.eval.ambiguity`): a 14-day window and exact counting with none of the matcher's caps. It gives up only above 40 candidates and reports those accepts as unchecked, never as safe. It never uses the matcher's own settings, so narrowing the matcher's window can't make it look safer (ADR-020) |
| Justified abstentions | true Loop B matches left unaccepted whose credit the eval finds ambiguous |
| Agent false-accept rate | agent auto-resolutions that passed the gate but are wrong ÷ agent auto-resolutions |
| Gate rejects | agent proposals blocked by the gate (count and by reason) |
| Budget exhaustion | exceptions ending `UNRESOLVED` because a budget ran out |
| Mean steps | mean agent steps per exception |
| Value | ₹ reconciled automatically (ledger amount of Loop A matches plus bank credit of Loop B matches) vs ₹ at risk in exceptions (computed in paise, shown in ₹) |

`report.json` has every Phase 4 metric per seed and per loop (match and exception metrics, categories, value, workload, unsafe accepts, wrong accepts, the funnel and the gate-reject count). With `--agent` it adds the agent's metrics (clusters, model calls, auto-resolutions, false accepts, gate rejects, budget hits). The markdown pools them per preset (counts summed over seeds, then divided) and per loop, shows the worst seed beside precision and match rate, and has a per-seed summary table. Scoring refuses to run if the ingested records aren't exactly the records ground truth partitions, so a dropped row can't flatter a ratio.

## Experiments

1. **Ablation:** S1 only → +S2 → +S3 → +agent. Shows what each layer buys.
2. **Noise sweep** (`concord sweep`): one knob at a time from 0 to its adversarial value in five steps (0, 25, 50, 75 and 100%), others at `realistic`, each point pooled over held-out seeds 100–104 at 2,000 orders. Deterministic stages only. Plots match rate and the ceiling; the table adds precision, worst-seed precision, and wrong and unsafe accepts.
3. **Scale** (`concord scale`): throughput at about 1k / 10k / 100k records (`realistic`, seed 100), each size matched three times with the median kept, per stage and end to end, on an otherwise idle machine.
4. **Held-out:** thresholds tuned on seeds 0–9 only; reported on seeds 100–119, which are never used for tuning.
5. **Real-data smoke test:** one real Razorpay test-mode settlement through the same pipeline (Phase 7).

## Protocol

- A run is reproducible from `(preset, seed, N, config, code version)`; the report header lists all five.
- Thresholds and policy settings are frozen in a config file before running held-out seeds. Changing them after seeing held-out numbers invalidates that report.
- Throughput is measured with the laptop otherwise idle; the report states CPU, RAM and OS.
- LLM responses are cached; the report states how many were cache hits vs fresh calls and which model produced them.

## Report

`uv run concord eval --presets easy,realistic,hard,adversarial --seeds 100-104 --n 2000` writes `reports/<report_id>/report.md` plus `report.json` (`--out` picks another directory). The report id hashes everything that decides the numbers, so a rerun repeats every number except the timings:

1. Header: run id, dataset parameters, config hash, code version, machine.
2. Headline table: match rate, precision, recall, throughput, false-accept rate, ₹ reconciled.
3. Funnel: records consumed at each stage.
4. Per-category exception table.
5. **Unresolved exceptions table:** every unresolved or needs-review exception with its category, ₹ at risk and diagnosis. Always included, never truncated silently: the markdown has a count per preset and category, then the largest by ₹ at risk up to `--max-rows` (default 200), and says how many more are in the JSON, which has every row.
6. Failures: every wrong accepted match, with its members and the ground-truth group it should have been.

## CI regression gate

CI runs `uv run concord eval-baseline`: `realistic`, seeds 0–2, 500 orders each, compared with the committed `eval/baseline.json`. The build fails if pooled precision or pooled match rate falls by more than 1 percentage point; recall is shown but not gated. It takes about 3 seconds and the numbers are identical on every machine, so any movement is a real change. After an intended change, refresh the baseline with `uv run concord eval-baseline --update` and say why in the PR.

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
- These numbers are from tuning seeds. The held-out results are in the next section.

## Phase 4 results (held-out seeds)

The full report is [docs/results/phase-4-heldout.md](results/phase-4-heldout.md): the metrics above per preset and per loop, a per-seed summary, the ablation, the funnel, the category table, the unresolved exceptions (22,875, summarised by category, the largest 150 listed) and every failure. It covers 4 presets × seeds 100–119 × 2,000 orders (80 datasets, 351,200 records; generator version 5, with settlement ties per ADR-021), deterministic stages only. These seeds were never used to tune anything; the matcher's settings were fixed in Phase 3. `report.json` (6.6 MB) is not committed; `uv run concord eval --presets easy,realistic,hard,adversarial --seeds 100-119 --n 2000 --max-rows 150` regenerates it, and every number in it, except the timings.

| Preset | Precision (worst seed) | Recall | Match rate (worst seed) | Ceiling | Wrong accepts | Unsafe accepts | Exceptions / 1k records | Records / s |
|---|---|---|---|---|---|---|---|---|
| easy | 100.00% (100.00%) | 100.00% | 98.98% (98.67%) | 98.98% | 0 | 0 | 9 | 10,243 |
| realistic | 100.00% (100.00%) | 99.88% | 96.30% (95.85%) | 96.41% | 0 | 2 | 27 | 8,280 |
| hard | 99.99% (99.94%) | 98.76% | 90.67% (89.88%) | 91.83% | 1 | 10 | 70 | 5,390 |
| adversarial | 99.99% (99.93%) | 94.60% | 80.39% (78.96%) | 84.97% | 2 | 35 | 150 | 2,444 |

- **Held-out numbers track the tuning seeds** (Phase 3 table above, generator version 4) to within half a point on every preset (`adversarial` moved most: 80.23% on tuning seeds, 80.39% held out), so the Phase 3 numbers weren't an artefact of the seeds they were checked on. On version 4 data, before settlement ties, the held-out `adversarial` match rate was 80.71%.
- **All three wrong accepts are the known Loop A residual risk** (ADR-016): an unpaid ledger entry and an unbooked payment whose receipts are one character apart, paired by `receipt_edit1`. There's one on `hard` (seed 115) and two on `adversarial` (seeds 100 and 103). Loop B made no wrong accept.
- **The matcher makes unsafe accepts once the data has ties** (ADR-021): 47 across the 60 non-easy datasets (2 `realistic`, 10 `hard`, 35 `adversarial`). Its pick was right in every one, and it also abstained on 113 ambiguous credits whose true match it left for review. In each, the matcher saw one fitting set because it trusted evidence the eval doesn't count as identity. In 25, the credit's own UTR was one character off a settlement's. In the other 22 (an exact-UTR anchor plus a subset, or amount and date alone), another credit had already been given an alternative settlement; in 9 of those, a further alternative was beyond the matcher's 10-day look-back. So the risk is in how far that evidence narrows the candidates, not in the per-credit tie check (ADR-017). The matcher is unchanged here; ADR-021 records the open decision.
- **Exception recall is ≥ 99.96%** on every loop and preset: true exceptions almost never get auto-matched. Exception precision falls with difficulty (Loop A: 100% on `easy`, 77.74% on `adversarial`) because the matcher leaves true matches for review rather than guess: 2,229 true matches weren't accepted, leaving 3,623 exceptions that hold only their records (a missed ledger entry and payment leave one each).
- **S2 does most of the work after S1.** On `adversarial`, S1 alone reaches 40.09%, S1+S2 78.53% and S3 adds 1.86 points through batched Loop B credits. S3 never fires in Loop A, which has no many-to-many cases left after S2.
- Timings are from an AMD Ryzen 9 8945HS laptop (16 logical CPUs, Windows 11, Python 3.12), one core, end to end including ingest. They vary a lot between runs on this machine: `easy`, whose data the tie knob doesn't change, ran at 11,168 records/s on generator version 4 and 10,243 here, and other presets moved further. Treat them as orders of magnitude, not a benchmark.

## Phase 5 results (agent, held-out seeds)

The controller agent (ADR-022) runs on what S1–S3 leave, with `qwen3.5:9b` through Ollama on the laptop's RTX 4060 (8 GB). Its evidence rules and policy were fixed on tuning seeds 0–9 before any held-out seed was run. The full report is [docs/results/phase-5-heldout.md](results/phase-5-heldout.md): 4 presets × seeds 100–119 × 2,000 orders, the same 80 datasets as Phase 4. `uv run concord eval --presets easy,realistic,hard,adversarial --seeds 100-119 --n 2000 --agent --max-rows 150` regenerates it. A rerun answers every model call from the reply cache, so every number except the timings repeats.

| Preset | Match rate, S1–S3 | Match rate, + agent (worst seed) | Ceiling | Recall, S1–S3 → + agent | Agent auto-resolutions | Agent false accepts (rate) | Wrong accepts, all |
|---|---|---|---|---|---|---|---|
| easy | 98.98% | 98.98% (98.67%) | 98.98% | 100.00% → 100.00% | 0 | 0 | 0 |
| realistic | 96.30% | 96.39% (95.94%) | 96.41% | 99.88% → 99.98% | 38 | 0 | 0 |
| hard | 90.67% | **91.58%** (90.96%) | 91.83% | 98.76% → 99.79% | 380 | **1 (0.26%)** | 2 |
| adversarial | 80.39% | 83.82% (82.77%) | 84.97% | 94.60% → 98.90% | 1,379 | 1 (0.07%) | 3 |

*Wrong accepts, all* counts the matcher's too: the three `receipt_edit1` accepts from Phase 4 are still there (one on `hard`, two on `adversarial`), plus one by the agent on each of `hard` and `adversarial`.

- **Phase 5 target met:** on held-out `hard` the agent raises the match rate over S1–S3 by 0.91 points, closing 78% of the gap to the ceiling, with a false-accept rate of 0.26% (target ≤ 0.5%). On `adversarial` it adds 3.43 points, closing 75% of the gap, at 0.07%. On `realistic` the matcher leaves little (0.11 points to the ceiling) and the agent takes 0.09 of it. On `easy` the evidence finds no candidate, so the model is never called.
- **Both false accepts are the same case:** seed 114, which `hard` and `adversarial` generate alike for this order. A ledger entry's real payment had been disputed and lost, and the matcher had put the entry, that payment and its adjustment into a `dispute_hold` exception. The agent paired the entry with an unbooked payment of the same ₹299 made minutes later, whose receipt (`INV-000807`) is two characters from the entry's (`INV-000815`). A rule that blocks a pairing when the entry's exact receipt belongs to another order would have stopped it. It isn't applied here, because changing the rules after seeing held-out numbers would invalidate them (Protocol above). Testing it needs the tuning seeds and a fresh held-out range.
- **Model use:** the model sees a cluster only when the evidence has a candidate for it: 412 of 5,990 clusters on `hard` (445 calls, 22 per dataset) and 1,565 of 12,202 on `adversarial` (1,744 calls, 87 per dataset), at about 5 s a call. That is about 2 minutes of GPU time per `hard` dataset and 7 per `adversarial` one.
  - The model vetoed one auto-resolvable pairing (on `adversarial`), and that case went to review.
  - It returned 16 invalid replies; each was retried once, then sent to review.
  - The gate blocked 24 proposals, all suggestions for review that broke an invariant, so no reviewer saw them.
  - 30 clusters ran out of their turn or tool budget and went to review.
- **Loop B gains nothing from the agent by design** (review only, ADR-022): its unsafe accepts (47) and justified abstentions (113) are the matcher's, unchanged from Phase 4.
- **Model down:** `concord eval --presets hard --seeds 100-119 --n 2000 --llm-down` completes all 20 datasets. The match rate is the matcher's 90.67%, nothing is auto-resolved, and every cluster goes to review marked "agent unavailable".
- **Tuning seeds** (`hard` 0–9, first-round code): 210 auto-resolved, 0 false, match rate 90.66% → 91.64%.
- Records/s in the report includes the model's time, so with the agent it says more about the GPU than the matcher. The `hard` run there was answered entirely from the reply cache and the others mostly fresh, which is why their timings aren't comparable.

## Phase 9 results (final eval, noise sweep, scale)

**Final eval.** The same 80 held-out datasets as Phases 4 and 5, run twice on the final code (ADR-026):
- **Deterministic stages alone,** on an otherwise idle machine, so the timings are fair: [docs/results/final-heldout-matcher.md](results/final-heldout-matcher.md).
- **With the agent,** replaying the model's saved replies from the Phase 5 run: [docs/results/final-heldout.md](results/final-heldout.md). Every reconciliation result (matches, exceptions, the agent's resolutions and false accepts) is the same as the Phase 5 report's. The timings and the cache counts differ, as they should: every reply came from the cache (0 fresh calls, against 1,527 fresh on `adversarial` in Phase 5), so the agent run's records per second measures the cache, not the model.

The README's results block is generated from both (`concord headline`, which refuses reports that don't pair run for run) and checked by two tests: one that the README renders from `docs/results/headline.json`, and one that the summary's numbers are the ones in these two committed reports.

**Noise sweep** ([docs/results/noise-sweep.md](results/noise-sweep.md)): each of the 14 knobs at 0, 25, 50, 75 and 100% of its `adversarial` value, everything else at `realistic`, five held-out seeds (100–104) of 2,000 orders per point: 350 datasets, deterministic stages only.
- **No wrong accepts at any point,** and precision was 100.00% on every seed. 73 unsafe accepts in total, about one per point; with settlement ties switched off there are none, so they come from the ties the `realistic` base already has (ADR-021).
- **Orphans cost the most:** at the `adversarial` orphan rate the match rate falls from 98.17% to 88.51%, and the ceiling falls with it (98.30% → 88.71%). The lost records have no partner, so they are exceptions, not misses.
- **Disputes come next** (96.77% → 94.53%, ceiling alike). Every other knob moves the match rate by less than 1 point.
- **The one gap that opens is receipt mismatches:** at 30% the match rate drops to 95.77% while the ceiling stays at 96.40%. A ledger entry whose receipt is a typo of another order's real receipt can't be paired safely by S1–S3; that's the case the agent was built for (Phase 5).
- Refunds slightly raise the match rate, because a refund row is an easy, exact match.

**Scale** ([docs/results/scale.md](results/scale.md)): `realistic`, seed 100, median of three runs on an idle machine.

| Records | Records / s, end to end | S1–S3 | Match rate | Precision |
|---|---|---|---|---|
| 997 | 10,385 | 80 ms | 95.28% | 100.00% |
| 9,992 | 6,751 | 1.2 s | 96.38% | 100.00% |
| 100,087 | 3,116 | 27.2 s | 96.31% | 100.00% |

- **The first stage is the scaling limit:** S1 takes 1.0 s at 10k records and 22.4 s at 100k, 22 times longer for 10 times the data. Its check that no other record's receipt is one character away from a pairing's compares groups of near-miss keys, and those groups grow with the data. An index over near-miss keys would fix it; it isn't done (ADR-026).
- 100k records still finish in about 32 s on one core.

## Targets (from the plan)

| Phase | Target |
|---|---|
| 3 | `easy`: precision 1.0, match rate ≥ 98% |
| 4 | report for 3 presets × 5 seeds; numbers in README (done: 4 presets × 20 held-out seeds) |
| 5 | `hard`: agent raises match rate over S1–S3 with false-accept rate ≤ 0.5% on held-out seeds (met: 90.67% → 91.58%, 0.26%) |
| 9 | final eval at scale; numbers in README match the latest report (done: generated block, checked by a test; scale run to 100k records) |
