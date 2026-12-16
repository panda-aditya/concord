# Evaluation

How Concord's numbers are measured. The synthetic generator emits ground truth (`truth.json`) alongside the three sources, so accuracy is measured, not estimated.

## Ground truth

`truth.json` for a dataset contains:

- `matches`: groups of record ids that truly belong together, per loop. Loop A groups are `{ledger ids, recon row ids}`; Loop B groups are `{settlement ids, bank credit ids}`.
- `exceptions`: records that should **not** be auto-matched, each with its true category (see `docs/DOMAIN.md`). Auto-matching any of them is a false positive.
- `meta`: preset, seed, N, generator version and config hash.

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

## Targets (from the plan)

| Phase | Target |
|---|---|
| 3 | `easy`: precision 1.0, match rate ≥ 98% |
| 5 | `hard`: agent raises match rate over S1–S3 with false-accept rate ≤ 0.5% on held-out seeds |
