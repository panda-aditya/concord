# Concord eval report `eval_551c818794d2`

80 datasets: presets easy, realistic, hard, adversarial × seeds 100–119, 2,000 orders each. Deterministic stages (S1–S3), then the controller agent on what they left (model `ollama:qwen3.5:9b`).

| | |
|---|---|
| Generated | 2026-12-18 05:05 UTC |
| Code / matcher / generator | 0.1.0 / 1 / 5 |
| Match config hash | `011d9367c668225e` |
| Agent / policy / model | 2 / `494023df2950e46f` / `ollama:qwen3.5:9b` |
| Machine | AMD Ryzen 9 8945HS w/ Radeon 780M Graphics, 16 logical CPUs, 15 GB, Windows-11, Python 3.12.13 |

Reproduce with `uv run concord eval --presets easy,realistic,hard,adversarial --seeds 100-119 --n 2000 --max-rows 150 --agent`. Every number except timings is identical on a rerun (the agent's model replies come from the reply cache; add `--llm-replay` to refuse fresh calls).

## Headline

Precision and recall are over ground-truth groups, match rate over records, all pooled across seeds; *min* is the worst seed. The ceiling is the share of records that belong to a true match; the rest are true exceptions, so a perfect run stops there.

| Preset | Precision (min) | Recall | Match rate (min) | Ceiling | Wrong accepts | Unsafe accepts | ₹ reconciled | ₹ in exceptions | Exceptions / 1k records | Records / s |
|---|---|---|---|---|---|---|---|---|---|---|
| easy | 100.00% (100.00%) | 100.00% | 98.98% (98.67%) | 98.98% | 0 | 0 | ₹30,50,24,725.83 | ₹60,88,779.89 | 9 | 6,479 |
| realistic | 100.00% (100.00%) | 99.98% | 96.39% (95.94%) | 96.41% | 0 | 2 | ₹27,08,82,715.82 | ₹1,20,53,700.96 | 27 | 4,594 |
| hard | 99.99% (99.94%) | 99.79% | 91.58% (90.96%) | 91.83% | 2 | 10 | ₹21,10,02,662.63 | ₹3,03,07,231.87 | 63 | 2,069 |
| adversarial | 99.99% (99.93%) | 98.90% | 83.82% (82.77%) | 84.97% | 3 | 35 | ₹12,88,16,970.54 | ₹5,60,24,856.51 | 124 | 992 |

Records/s is end to end (ingest plus all three stages, plus the agent and its model calls) on one core. ₹ reconciled is the ledger amount of Loop A matches plus the bank credits of Loop B matches; ₹ in exceptions sums each exception's amount at risk.

## By loop

Loop A is ledger ↔ Razorpay rows; Loop B is settlements ↔ bank credits. Exception precision and recall are over records: flagged records that are true exceptions, and true exceptions that were flagged. Category accuracy is over flagged true exceptions.

| Preset | Loop | Precision | Recall | Match rate | Ceiling | Exception precision | Exception recall | Category accuracy | Exceptions | Needs review |
|---|---|---|---|---|---|---|---|---|---|---|
| easy | A | 100.00% | 100.00% | 98.98% | 98.98% | 100.00% | 100.00% | 100.00% | 813 | 813 |
| easy | B | 100.00% | 100.00% | 98.98% | 98.98% | 100.00% | 100.00% | 100.00% | 48 | 48 |
| realistic | A | 100.00% | 99.98% | 96.39% | 96.40% | 99.46% | 100.00% | 99.76% | 2,249 | 2,249 |
| realistic | B | 100.00% | 100.00% | 96.46% | 96.46% | 100.00% | 100.00% | 100.00% | 119 | 119 |
| hard | A | 99.99% | 99.86% | 91.70% | 91.84% | 98.27% | 99.94% | 99.32% | 5,377 | 5,377 |
| hard | B | 100.00% | 98.15% | 89.03% | 91.55% | 76.99% | 100.00% | 100.00% | 268 | 259 |
| adversarial | A | 99.99% | 99.26% | 84.34% | 85.04% | 95.50% | 99.95% | 97.73% | 10,487 | 10,487 |
| adversarial | B | 100.00% | 88.44% | 71.89% | 83.34% | 59.26% | 100.00% | 96.59% | 545 | 490 |

**Unsafe accepts** are Loop B accepts of a bank credit that more than one set of settlements could pay, by the eval's own check (14-day window, no caps borrowed from the matcher), counted even when the pick is right. **Justified abstentions** are true Loop B matches left unmatched because their credit is ambiguous. A credit with more than 40 candidates is too crowded to count and is shown as unchecked, never as safe.

| Preset | Unsafe accepts | Unchecked accepts | Justified abstentions | Unchecked abstentions |
|---|---|---|---|---|
| easy | 0 | 0 | 0 | 0 |
| realistic | 2 | 0 | 0 | 0 |
| hard | 10 | 0 | 17 | 0 |
| adversarial | 35 | 0 | 96 | 0 |

## Ablation

Each step adds one stage to the previous; *time* is the matcher alone, mean per dataset, plus the agent (model calls included) for the agent step.

| Preset | S1 | S1+S2 | S1+S2+S3 | S1+S2+S3+agent |
|---|---|---|---|---|
| easy | 91.71% (100.00%) · 323 ms | 98.98% (100.00%) · 360 ms | 98.98% (100.00%) · 377 ms | 98.98% (100.00%) · 561 ms |
| realistic | 81.31% (100.00%) · 439 ms | 95.53% (100.00%) · 478 ms | 96.30% (100.00%) · 505 ms | 96.39% (100.00%) · 815 ms |
| hard | 61.61% (100.00%) · 1,000 ms | 89.10% (99.94%) · 1,121 ms | 90.67% (99.94%) · 1,230 ms | 91.58% (99.94%) · 1,997 ms |
| adversarial | 40.09% (100.00%) · 2,113 ms | 78.53% (99.93%) · 2,611 ms | 80.39% (99.93%) · 2,737 ms | 83.82% (99.93%) · 4,306 ms |

Each cell is the pooled match rate, the worst seed's precision in brackets, and the mean matcher time per dataset.

## Agent

The controller agent works on the clusters of exceptions the matcher left. It sends a cluster to the model only when the deterministic search finds a candidate resolution for it; the rest go to review with the matcher's diagnosis. *Auto-resolved* matches passed the gate and the policy (ADR-022). *False accepts* are auto-resolutions that aren't exactly a ground-truth group; the false-accept rate is false accepts over auto-resolutions. *Gate rejects* are agent proposals the gate blocked. *Declined* counts clusters where the evidence allowed an auto-resolution but the model asked for review.

| Preset | Clusters | Sent to model | Auto-resolved | False accepts (rate) | Gate rejects | Declined | Left for review | Budget hits | Invalid replies | Mean steps | Model calls (fresh / cached) | Agent time |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| easy | 861 | 0 | 0 | 0 (n/a) | 0 | 0 | 861 | 0 | 0 | 0.00 | 0 / 0 | 183 ms |
| realistic | 2,402 | 42 | 38 | 0 (0.00%) | 0 | 0 | 2,364 | 0 | 0 | 1.00 | 0 / 42 | 309 ms |
| hard | 5,990 | 412 | 380 | 1 (0.26%) | 3 | 0 | 5,606 | 4 | 2 | 1.15 | 0 / 445 | 767 ms |
| adversarial | 12,202 | 1,565 | 1,379 | 1 (0.07%) | 21 | 1 | 10,797 | 26 | 14 | 1.21 | 0 / 1,744 | 1,569 ms |

Mean steps is model turns plus tool calls per cluster sent to the model. Agent time is the mean per dataset, model calls included; cached replies cost almost nothing, so it depends on how many calls were fresh.

## Funnel

Records consumed at each stage (summed over seeds), and what was left as exceptions. A rule can fire in a later pass once the records it waited on are consumed, so a stage's count includes those.

| Preset | Loop | Records | S1 | S2 | S3 | Agent | Left in exceptions | Ingest issues |
|---|---|---|---|---|---|---|---|---|
| easy | A | 81,587 | 74,484 | 6,276 | 0 | 0 | 827 | 0 |
| easy | B | 4,724 | 4,676 | 0 | 0 | 0 | 48 | — |
| realistic | A | 83,138 | 67,874 | 12,185 | 0 | 78 | 3,001 | 0 |
| realistic | B | 4,441 | 3,372 | 234 | 678 | 0 | 157 | — |
| hard | A | 84,829 | 53,174 | 23,813 | 0 | 808 | 7,034 | 0 |
| hard | B | 4,002 | 1,734 | 436 | 1,393 | 0 | 439 | — |
| adversarial | A | 84,775 | 35,112 | 33,362 | 0 | 3,032 | 13,269 | 0 |
| adversarial | B | 3,704 | 564 | 446 | 1,653 | 0 | 1,041 | — |

Ingest issues (rows ingest couldn't read) are counted once per dataset, on the A row.

## Exception categories

Records per category, pooled over every dataset in the report. *Truth* is ground truth, *flagged* is what the run assigned, *correct* is both. Categories that ground truth never uses (ambiguous matches, say) are true matches the matcher left for review: their precision is 0 by construction.

| Category | Truth | Flagged | Correct | Precision | Recall |
|---|---|---|---|---|---|
| `orphan_payment` | 7,179 | 7,662 | 7,141 | 93.20% | 99.47% |
| `orphan_ledger` | 7,168 | 7,464 | 7,139 | 95.64% | 99.59% |
| `partial_payment` | 4,774 | 4,636 | 4,605 | 99.33% | 96.45% |
| `dispute_hold` | 3,198 | 3,088 | 3,087 | 99.96% | 96.52% |
| `adjustment` | 1,088 | 1,088 | 1,088 | 100.00% | 100.00% |
| `unexplained_deduction` | 600 | 583 | 583 | 100.00% | 97.16% |
| `orphan_bank_credit` | 405 | 417 | 405 | 97.12% | 100.00% |
| `unsettled` | 155 | 190 | 154 | 81.05% | 99.35% |
| `ambiguous_match` | 0 | 144 | 0 | 0.00% | — |
| `batched_credit_ambiguous` | 0 | 493 | 0 | 0.00% | — |
| `garbled_utr` | 0 | 2 | 0 | 0.00% | — |
| `missing_utr` | 0 | 3 | 0 | 0.00% | — |
| `overpayment` | 0 | 56 | 0 | 0.00% | — |
| `partial_refund` | 0 | 39 | 0 | 0.00% | — |

<details><summary>easy</summary>

| Category | Truth | Flagged | Correct | Precision | Recall |
|---|---|---|---|---|---|
| `orphan_ledger` | 419 | 419 | 419 | 100.00% | 100.00% |
| `orphan_payment` | 408 | 408 | 408 | 100.00% | 100.00% |
| `orphan_bank_credit` | 28 | 28 | 28 | 100.00% | 100.00% |
| `unsettled` | 20 | 20 | 20 | 100.00% | 100.00% |

</details>

<details><summary>realistic</summary>

| Category | Truth | Flagged | Correct | Precision | Recall |
|---|---|---|---|---|---|
| `orphan_payment` | 839 | 853 | 839 | 98.35% | 100.00% |
| `orphan_ledger` | 792 | 801 | 792 | 98.87% | 100.00% |
| `partial_payment` | 784 | 780 | 780 | 100.00% | 99.48% |
| `dispute_hold` | 477 | 474 | 474 | 100.00% | 99.37% |
| `adjustment` | 93 | 93 | 93 | 100.00% | 100.00% |
| `unexplained_deduction` | 71 | 71 | 71 | 100.00% | 100.00% |
| `orphan_bank_credit` | 49 | 49 | 49 | 100.00% | 100.00% |
| `unsettled` | 37 | 37 | 37 | 100.00% | 100.00% |

</details>

<details><summary>hard</summary>

| Category | Truth | Flagged | Correct | Precision | Recall |
|---|---|---|---|---|---|
| `orphan_payment` | 2,001 | 2,094 | 1,998 | 95.41% | 99.85% |
| `orphan_ledger` | 1,969 | 2,029 | 1,967 | 96.94% | 99.89% |
| `partial_payment` | 1,454 | 1,434 | 1,432 | 99.86% | 98.48% |
| `dispute_hold` | 1,179 | 1,155 | 1,155 | 100.00% | 97.96% |
| `adjustment` | 314 | 314 | 314 | 100.00% | 100.00% |
| `unexplained_deduction` | 182 | 182 | 182 | 100.00% | 100.00% |
| `orphan_bank_credit` | 111 | 115 | 111 | 96.52% | 100.00% |
| `unsettled` | 45 | 53 | 45 | 84.90% | 100.00% |
| `ambiguous_match` | 0 | 6 | 0 | 0.00% | — |
| `batched_credit_ambiguous` | 0 | 88 | 0 | 0.00% | — |
| `missing_utr` | 0 | 1 | 0 | 0.00% | — |
| `overpayment` | 0 | 6 | 0 | 0.00% | — |

</details>

<details><summary>adversarial</summary>

| Category | Truth | Flagged | Correct | Precision | Recall |
|---|---|---|---|---|---|
| `orphan_ledger` | 3,988 | 4,215 | 3,961 | 93.97% | 99.32% |
| `orphan_payment` | 3,931 | 4,307 | 3,896 | 90.45% | 99.10% |
| `partial_payment` | 2,536 | 2,422 | 2,393 | 98.80% | 94.36% |
| `dispute_hold` | 1,542 | 1,459 | 1,458 | 99.93% | 94.55% |
| `adjustment` | 681 | 681 | 681 | 100.00% | 100.00% |
| `unexplained_deduction` | 347 | 330 | 330 | 100.00% | 95.10% |
| `orphan_bank_credit` | 217 | 225 | 217 | 96.44% | 100.00% |
| `unsettled` | 53 | 80 | 52 | 65.00% | 98.11% |
| `ambiguous_match` | 0 | 138 | 0 | 0.00% | — |
| `batched_credit_ambiguous` | 0 | 405 | 0 | 0.00% | — |
| `garbled_utr` | 0 | 2 | 0 | 0.00% | — |
| `missing_utr` | 0 | 2 | 0 | 0.00% | — |
| `overpayment` | 0 | 50 | 0 | 0.00% | — |
| `partial_refund` | 0 | 39 | 0 | 0.00% | — |

</details>

## Per seed

| Preset | Seed | Records | Precision | Recall | Match rate | Wrong | Unsafe | Exceptions | Match time |
|---|---|---|---|---|---|---|---|---|---|
| easy | 100 | 4,305 | 100.00% | 100.00% | 99.25% | 0 | 0 | 32 | 358 ms |
| easy | 101 | 4,310 | 100.00% | 100.00% | 99.02% | 0 | 0 | 42 | 396 ms |
| easy | 102 | 4,309 | 100.00% | 100.00% | 98.97% | 0 | 0 | 42 | 388 ms |
| easy | 103 | 4,306 | 100.00% | 100.00% | 98.90% | 0 | 0 | 47 | 354 ms |
| easy | 104 | 4,309 | 100.00% | 100.00% | 99.00% | 0 | 0 | 43 | 434 ms |
| easy | 105 | 4,311 | 100.00% | 100.00% | 98.97% | 0 | 0 | 44 | 365 ms |
| easy | 106 | 4,328 | 100.00% | 100.00% | 99.19% | 0 | 0 | 35 | 367 ms |
| easy | 107 | 4,314 | 100.00% | 100.00% | 99.16% | 0 | 0 | 35 | 398 ms |
| easy | 108 | 4,308 | 100.00% | 100.00% | 99.07% | 0 | 0 | 40 | 335 ms |
| easy | 109 | 4,337 | 100.00% | 100.00% | 99.07% | 0 | 0 | 38 | 371 ms |
| easy | 110 | 4,322 | 100.00% | 100.00% | 98.68% | 0 | 0 | 57 | 417 ms |
| easy | 111 | 4,313 | 100.00% | 100.00% | 98.67% | 0 | 0 | 57 | 329 ms |
| easy | 112 | 4,307 | 100.00% | 100.00% | 98.95% | 0 | 0 | 43 | 344 ms |
| easy | 113 | 4,339 | 100.00% | 100.00% | 99.03% | 0 | 0 | 42 | 440 ms |
| easy | 114 | 4,329 | 100.00% | 100.00% | 99.14% | 0 | 0 | 37 | 337 ms |
| easy | 115 | 4,320 | 100.00% | 100.00% | 99.00% | 0 | 0 | 43 | 340 ms |
| easy | 116 | 4,307 | 100.00% | 100.00% | 98.69% | 0 | 0 | 53 | 434 ms |
| easy | 117 | 4,315 | 100.00% | 100.00% | 99.02% | 0 | 0 | 39 | 337 ms |
| easy | 118 | 4,301 | 100.00% | 100.00% | 98.93% | 0 | 0 | 45 | 406 ms |
| easy | 119 | 4,321 | 100.00% | 100.00% | 98.91% | 0 | 0 | 47 | 406 ms |
| realistic | 100 | 4,365 | 100.00% | 100.00% | 96.28% | 0 | 0 | 113 | 517 ms |
| realistic | 101 | 4,381 | 100.00% | 100.00% | 96.41% | 0 | 1 | 124 | 520 ms |
| realistic | 102 | 4,382 | 100.00% | 100.00% | 96.73% | 0 | 0 | 109 | 608 ms |
| realistic | 103 | 4,360 | 100.00% | 100.00% | 96.51% | 0 | 0 | 117 | 484 ms |
| realistic | 104 | 4,369 | 100.00% | 99.94% | 96.01% | 0 | 0 | 126 | 546 ms |
| realistic | 105 | 4,381 | 100.00% | 100.00% | 96.00% | 0 | 0 | 126 | 547 ms |
| realistic | 106 | 4,405 | 100.00% | 100.00% | 96.84% | 0 | 0 | 106 | 539 ms |
| realistic | 107 | 4,340 | 100.00% | 100.00% | 96.91% | 0 | 0 | 103 | 436 ms |
| realistic | 108 | 4,374 | 100.00% | 100.00% | 96.43% | 0 | 0 | 117 | 519 ms |
| realistic | 109 | 4,391 | 100.00% | 100.00% | 96.15% | 0 | 0 | 118 | 498 ms |
| realistic | 110 | 4,399 | 100.00% | 100.00% | 96.04% | 0 | 0 | 136 | 439 ms |
| realistic | 111 | 4,372 | 100.00% | 100.00% | 96.54% | 0 | 0 | 118 | 527 ms |
| realistic | 112 | 4,362 | 100.00% | 100.00% | 95.94% | 0 | 0 | 127 | 474 ms |
| realistic | 113 | 4,409 | 100.00% | 99.95% | 96.68% | 0 | 0 | 108 | 483 ms |
| realistic | 114 | 4,378 | 100.00% | 100.00% | 97.03% | 0 | 0 | 102 | 388 ms |
| realistic | 115 | 4,384 | 100.00% | 100.00% | 96.66% | 0 | 0 | 112 | 476 ms |
| realistic | 116 | 4,377 | 100.00% | 99.89% | 96.00% | 0 | 1 | 135 | 495 ms |
| realistic | 117 | 4,377 | 100.00% | 100.00% | 96.23% | 0 | 0 | 120 | 406 ms |
| realistic | 118 | 4,371 | 100.00% | 99.94% | 96.08% | 0 | 0 | 128 | 636 ms |
| realistic | 119 | 4,402 | 100.00% | 99.94% | 96.31% | 0 | 0 | 123 | 581 ms |
| hard | 100 | 4,423 | 100.00% | 99.94% | 92.31% | 0 | 0 | 250 | 1,145 ms |
| hard | 101 | 4,454 | 100.00% | 99.83% | 91.85% | 0 | 0 | 280 | 1,252 ms |
| hard | 102 | 4,433 | 100.00% | 99.83% | 91.49% | 0 | 0 | 286 | 850 ms |
| hard | 103 | 4,447 | 100.00% | 99.45% | 91.36% | 0 | 2 | 286 | 1,279 ms |
| hard | 104 | 4,391 | 100.00% | 99.83% | 91.25% | 0 | 2 | 292 | 719 ms |
| hard | 105 | 4,438 | 100.00% | 99.67% | 90.96% | 0 | 0 | 295 | 1,103 ms |
| hard | 106 | 4,445 | 100.00% | 99.78% | 91.13% | 0 | 0 | 291 | 1,162 ms |
| hard | 107 | 4,417 | 100.00% | 99.78% | 91.69% | 0 | 0 | 276 | 1,144 ms |
| hard | 108 | 4,424 | 100.00% | 99.78% | 91.95% | 0 | 0 | 274 | 1,046 ms |
| hard | 109 | 4,412 | 100.00% | 99.83% | 91.25% | 0 | 0 | 289 | 1,121 ms |
| hard | 110 | 4,474 | 100.00% | 99.94% | 91.70% | 0 | 0 | 289 | 1,073 ms |
| hard | 111 | 4,435 | 100.00% | 99.83% | 91.52% | 0 | 0 | 291 | 1,089 ms |
| hard | 112 | 4,432 | 100.00% | 99.83% | 91.04% | 0 | 0 | 299 | 1,381 ms |
| hard | 113 | 4,467 | 100.00% | 99.78% | 91.76% | 0 | 0 | 277 | 1,213 ms |
| hard | 114 | 4,439 | 99.94% | 99.94% | 92.45% | 1 | 0 | 249 | 1,514 ms |
| hard | 115 | 4,455 | 99.94% | 99.94% | 92.32% | 1 | 2 | 267 | 1,180 ms |
| hard | 116 | 4,469 | 100.00% | 99.45% | 91.04% | 0 | 0 | 299 | 2,081 ms |
| hard | 117 | 4,469 | 100.00% | 99.89% | 92.25% | 0 | 1 | 265 | 1,378 ms |
| hard | 118 | 4,421 | 100.00% | 99.83% | 91.06% | 0 | 2 | 300 | 1,358 ms |
| hard | 119 | 4,486 | 100.00% | 99.61% | 91.28% | 0 | 1 | 290 | 1,518 ms |
| adversarial | 100 | 4,389 | 99.93% | 98.94% | 84.73% | 1 | 3 | 522 | 2,917 ms |
| adversarial | 101 | 4,445 | 100.00% | 98.88% | 84.52% | 0 | 1 | 535 | 2,906 ms |
| adversarial | 102 | 4,402 | 100.00% | 98.68% | 83.73% | 0 | 2 | 560 | 2,996 ms |
| adversarial | 103 | 4,400 | 99.93% | 98.44% | 84.02% | 1 | 1 | 549 | 2,785 ms |
| adversarial | 104 | 4,372 | 100.00% | 99.12% | 84.35% | 0 | 5 | 545 | 2,211 ms |
| adversarial | 105 | 4,436 | 100.00% | 98.30% | 82.77% | 0 | 3 | 567 | 2,746 ms |
| adversarial | 106 | 4,421 | 100.00% | 98.62% | 83.19% | 0 | 1 | 557 | 3,663 ms |
| adversarial | 107 | 4,424 | 100.00% | 99.00% | 84.19% | 0 | 1 | 543 | 2,132 ms |
| adversarial | 108 | 4,408 | 100.00% | 98.87% | 83.28% | 0 | 3 | 561 | 2,293 ms |
| adversarial | 109 | 4,414 | 100.00% | 99.23% | 82.91% | 0 | 5 | 577 | 2,692 ms |
| adversarial | 110 | 4,415 | 100.00% | 99.68% | 84.19% | 0 | 2 | 555 | 3,076 ms |
| adversarial | 111 | 4,441 | 100.00% | 99.00% | 83.44% | 0 | 0 | 552 | 2,858 ms |
| adversarial | 112 | 4,411 | 100.00% | 98.81% | 83.83% | 0 | 3 | 554 | 3,071 ms |
| adversarial | 113 | 4,449 | 100.00% | 98.93% | 83.99% | 0 | 0 | 560 | 2,646 ms |
| adversarial | 114 | 4,450 | 99.93% | 99.31% | 84.53% | 1 | 0 | 518 | 2,586 ms |
| adversarial | 115 | 4,460 | 100.00% | 98.69% | 83.67% | 0 | 1 | 559 | 2,909 ms |
| adversarial | 116 | 4,447 | 100.00% | 98.36% | 83.31% | 0 | 0 | 576 | 2,681 ms |
| adversarial | 117 | 4,441 | 100.00% | 99.19% | 84.35% | 0 | 1 | 538 | 2,600 ms |
| adversarial | 118 | 4,379 | 100.00% | 99.23% | 83.58% | 0 | 2 | 560 | 2,554 ms |
| adversarial | 119 | 4,475 | 100.00% | 98.63% | 83.86% | 0 | 1 | 544 | 2,418 ms |

## Unresolved exceptions

Every exception the runs left for a person: 19,906 in total. 19,175 hold only true exceptions, 677 hold only records of true matches the matcher didn't take, and 54 mix records with different truth labels (a true match and an exception, or two exception categories). In all, 434 true matches were not accepted; one missed match can leave more than one exception (a ledger entry and its payment, say). *Truth* is a category when every record is a true exception of it, `match` when every record belongs to a true match, otherwise `mixed`.

| Preset | Category | Exceptions | ₹ at risk |
|---|---|---|---|
| easy | `orphan_bank_credit` | 28 | ₹26,03,121.26 |
| easy | `orphan_payment` | 394 | ₹15,76,965.20 |
| easy | `orphan_ledger` | 419 | ₹14,63,435.45 |
| easy | `unsettled` | 20 | ₹4,45,257.98 |
| realistic | `orphan_bank_credit` | 49 | ₹45,24,754.83 |
| realistic | `orphan_ledger` | 801 | ₹26,00,901.43 |
| realistic | `orphan_payment` | 807 | ₹25,58,234.17 |
| realistic | `unsettled` | 37 | ₹9,42,193.95 |
| realistic | `dispute_hold` | 158 | ₹9,19,888.14 |
| realistic | `partial_payment` | 390 | ₹4,89,525.03 |
| realistic | `adjustment` | 93 | ₹9,732.43 |
| realistic | `unexplained_deduction` | 33 | ₹8,470.98 |
| hard | `orphan_bank_credit` | 113 | ₹1,15,85,985.36 |
| hard | `orphan_ledger` | 2,029 | ₹55,99,871.42 |
| hard | `orphan_payment` | 1,928 | ₹53,47,377.33 |
| hard | `batched_credit_ambiguous` | 25 | ₹32,88,786.13 |
| hard | `unsettled` | 53 | ₹19,18,428.44 |
| hard | `dispute_hold` | 385 | ₹14,49,416.78 |
| hard | `partial_payment` | 717 | ₹7,94,511.76 |
| hard | `missing_utr` | 1 | ₹2,65,999.60 |
| hard | `adjustment` | 314 | ₹32,149.37 |
| hard | `unexplained_deduction` | 76 | ₹18,768.68 |
| hard | `ambiguous_match` | 2 | ₹3,218.00 |
| hard | `overpayment` | 2 | ₹2,719.00 |
| adversarial | `orphan_bank_credit` | 221 | ₹2,22,44,417.76 |
| adversarial | `batched_credit_ambiguous` | 118 | ₹1,13,88,650.91 |
| adversarial | `orphan_ledger` | 4,215 | ₹88,96,511.49 |
| adversarial | `orphan_payment` | 3,811 | ₹72,17,522.26 |
| adversarial | `unsettled` | 80 | ₹23,66,103.28 |
| adversarial | `dispute_hold` | 487 | ₹12,57,344.51 |
| adversarial | `partial_payment` | 1,209 | ₹9,95,940.59 |
| adversarial | `unexplained_deduction` | 123 | ₹9,46,305.79 |
| adversarial | `missing_utr` | 2 | ₹2,42,386.50 |
| adversarial | `garbled_utr` | 1 | ₹1,79,954.79 |
| adversarial | `partial_refund` | 13 | ₹1,49,997.00 |
| adversarial | `adjustment` | 681 | ₹69,528.96 |
| adversarial | `overpayment` | 22 | ₹38,095.20 |
| adversarial | `ambiguous_match` | 49 | ₹32,097.47 |

The 150 largest by ₹ at risk are below; the other 19,756 are in `report.json` (`runs[].metrics.unresolved`).

| Preset | Seed | Exception | Loop | Category | ₹ at risk | Records | Truth | Diagnosis |
|---|---|---|---|---|---|---|---|---|
| adversarial | 116 | `XB-93e6ef82d3bdf727` | B | `unexplained_deduction` | ₹4,68,167.25 | 1 | unexplained_deduction | short of 3 possible sets of settlements (no candidate resolution found) |
| hard | 108 | `XB-73e0505572c93210` | B | `orphan_bank_credit` | ₹3,79,833.67 | 2 | match | its UTR names setl_9wdMc0cbeRAZie, out of window (no candidate resolution found) |
| adversarial | 116 | `XB-45b9ca8c9c0ea0cd` | B | `batched_credit_ambiguous` | ₹3,35,720.05 | 4 | match | Bank credit bnk_000036 (value_date 2027-01-08) matches settlements setl_SULFg62Lchot19 and setl_j7DbE6oJYpli5e exactly. The sum of the two settlements (7,361,64 + 20,958,547 = 28,320,191) does not match the bank credit amount (21,694,711). Wait, let me re-calculate. 736164 + 20958547 = 21694711. The sum is exactly equal to the bank credit amount. The gate passed with delta 0. This is a valid match. |
| hard | 109 | `XB-26f5adf39f035417` | B | `unsettled` | ₹3,35,154.00 | 1 | unsettled | not processed by Razorpay yet (no UTR) (no candidate resolution found) |
| realistic | 109 | `XB-26f5adf39f035417` | B | `unsettled` | ₹3,33,727.00 | 1 | unsettled | not processed by Razorpay yet (no UTR) (no candidate resolution found) |
| hard | 119 | `XB-bec7aa1f0e1287bf` | B | `batched_credit_ambiguous` | ₹3,28,571.85 | 4 | match | 2 sets of settlements fit: setl_apJP5qVddpWOUA+setl_ghcSPMvFPskTDT; setl_apJP5qVddpWOUA+setl_vFdYox1NZnFlrw (no answer within 4 turns) |
| adversarial | 107 | `XB-3bd4d6bb8fc99a7d` | B | `batched_credit_ambiguous` | ₹2,91,945.27 | 6 | match | Bank credit bnk_000031 (15299867) matches exactly with settlements setl_8R36txieYtoctO (13721335) and setl_eJrCzKy8JOtmi7 (1578532). The sum is 15299867, delta is 0. Narration contains UTR 17978375866NEYD which matches settlement setl_eJrCzKy8JOtmi7's UTR 17978375866ne6yd (case-insensitive). Timing fits: credit date 2026-12-23, settlements on 2026-12-21 and 2026-12-23. This pairing is clean and leaves the other ambiguous sets for bnk_000033 to be resolved later. |
| adversarial | 105 | `XB-0b97de00e36608ef` | B | `batched_credit_ambiguous` | ₹2,73,615.83 | 5 | match | Bank credit bnk_000063 (10,569,088 paise) matches exactly with the sum of settlements setl_GJjnzjH1N6Vr4e (5,039,763), setl_bqUkTTi6OouPhd (4,898,113), and setl_uz09fZqxnyK7JM (631,212). The UTRs in the bank narration ('1803535192Xrbvrg') align with settlement setl_bqUkTTi6OouPhd. Timing is consistent: settlements dated 2027-02-25 to 2027-03-02 precede the bank credit value date of 2027-03-04. |
| adversarial | 119 | `XB-994287c042023053` | B | `batched_credit_ambiguous` | ₹2,73,283.07 | 4 | match | Bank credit bnk_000044 (27,328,307 paise) matches exactly with settlements setl_4UFHMj5pLJ0lUZ (3,001,364 paise) and setl_5WXKFzUiZdLd1q (24,326,943 paise). The sum of the two settlements equals the bank credit amount exactly. Timing is consistent: both settlements occurred on 2027-01-20 and 2027-01-21, with the bank credit dated 2027-01-22. Narration references match (UTR 18004256143T6Zkj in narration matches setl_5WXKFzUiZdLd1q's UTR). No other leftover records fit this bank credit. |
| adversarial | 104 | `XB-31922b1f4181ac87` | B | `batched_credit_ambiguous` | ₹2,66,651.68 | 6 | match | Bank credit bnk_000039 (value_date 2027-01-12, amount 3572902) matches settlement setl_AOJd96yXFeRBbI (date 2027-01-07, amount 3572902). The amounts are identical. The timing fits within standard reconciliation windows (settlement date prior to bank credit value date). This is a clean 1:1 match with no ambiguity. |
| hard | 111 | `XB-1efe8c658d47dd8c` | B | `missing_utr` | ₹2,65,999.60 | 1 | match | Razorpay credit with no UTR, and no settlement amount fits (no candidate resolution found) |
| hard | 106 | `XB-269ffa0af7ac8f15` | B | `batched_credit_ambiguous` | ₹2,65,361.36 | 4 | match | The bank credit bnk_000066 (26,536,136 paise) matches exactly with the sum of settlements setl_ZPbW402HEx4rFi (12,177,502), setl_p9GhTZ5JI58Jz1 (1,293,691), and setl_qjSslFyx7SJUt6 (13,064,943). The gate confirms delta=0. This pairing is unique for bnk_000066 as the other potential subset for this credit was not found. The remaining records (bnk_000070 and its two settlement options) will be addressed in a subsequent turn. |
| adversarial | 113 | `XB-ad1399aaef6de48e` | B | `batched_credit_ambiguous` | ₹2,55,314.82 | 4 | mixed | Bank credit bnk_000016 (25,53,148 paise) matches exactly with settlements setl_0GIry6PKo7LxIo (12,76,574 paise) and setl_Hs1T3ObbPN0VZR (12,76,574 paise). The sum of the two settlements equals the bank credit amount. Timing fits: both settlements are dated 2026-11-23 and 2026-11-25, while the bank credit value date is 2026-11-25 (within acceptable reconciliation window). Narration 'NEFT CR-179558317740XJRM' aligns with UTR of setl_0GIry6PKo7LxIo. This pairing resolves the ambiguity noted by the deterministic matcher, leaving only setl_eBihEoREfvBcbG unmatched for future processing. |
| adversarial | 119 | `XB-268a0af728e6bd61` | B | `batched_credit_ambiguous` | ₹2,36,419.12 | 6 | mixed | 2 sets of settlements fit: setl_g1QjeXgHgLUDpF+setl_hVFj2s4F1QgzL2+setl_n5Q01BbvzaTwNa+setl_zmQagrlyZDjheC; setl_g1QjeXgHgLUDpF+setl_n5Q01BbvzaTwNa+setl_oth9hkfmYe3U8s+setl_zmQagrlyZDjheC (no answer within 4 turns) |
| adversarial | 105 | `XB-8e1fa3e6b1e17bd9` | B | `batched_credit_ambiguous` | ₹2,32,307.25 | 4 | match | Bank credit bnk_000063 (10,569,088 paise) matches exactly with the sum of settlements setl_GJjnzjH1N6Vr4e (5,039,763), setl_bqUkTTi6OouPhd (4,898,113), and setl_uz09fZqxnyK7JM (631,212). The UTRs in the bank narration ('1803535192Xrbvrg') align with settlement setl_bqUkTTi6OouPhd. Timing is consistent: settlements dated 2027-02-25 to 2027-03-02 precede the bank credit value date of 2027-03-04. |
| adversarial | 116 | `XB-13b2ffdf5a69ccf1` | B | `batched_credit_ambiguous` | ₹2,16,947.11 | 4 | match | Bank credit bnk_000036 (value_date 2027-01-08) matches settlements setl_SULFg62Lchot19 and setl_j7DbE6oJYpli5e exactly. The sum of the two settlements (7,361,64 + 20,958,547 = 28,320,191) does not match the bank credit amount (21,694,711). Wait, let me re-calculate. 736164 + 20958547 = 21694711. The sum is exactly equal to the bank credit amount. The gate passed with delta 0. This is a valid match. |
| adversarial | 103 | `XB-3fbf8fdad89f553e` | B | `batched_credit_ambiguous` | ₹2,15,953.70 | 3 | match | Bank credit bnk_000065 (21,595,370 paise) matches exactly with settlements setl_Uef5ym47W3BWzE (5,130,338) and setl_ohBrb9Hv8whpGV (16,465,032). The sum is exact. Timing fits: credit value_date 2027-03-01 aligns with settlement dates 2027-02-24 and 2027-03-02. No other leftover records fit this bank credit. |
| adversarial | 115 | `XB-653560ce8b493bff` | B | `batched_credit_ambiguous` | ₹2,10,359.95 | 6 | match | 2 sets of settlements fit: setl_7MW1Z9ycGLYlmw+setl_Dc0SQmTjI9KJuY+setl_j3ZUWv77wdE30w+setl_jUdcCCIZrKwE7B; setl_7MW1Z9ycGLYlmw+setl_hpqjHybhaYxfrI+setl_j3ZUWv77wdE30w+setl_jUdcCCIZrKwE7B (no answer within 4 turns) |
| adversarial | 111 | `XB-80cd27ec544ffcd6` | B | `batched_credit_ambiguous` | ₹2,06,431.63 | 5 | match | The bank credit bnk_000091 (amount 19099893, value_date 2027-03-29) matches exactly with settlement setl_qYh8qk9MBoycjX (amount 19099893, date 2027-03-29). The amounts are identical and the dates align perfectly. This is a complete balance for both records. |
| adversarial | 113 | `XB-62c84a73cfd4aafc` | B | `batched_credit_ambiguous` | ₹2,05,179.85 | 4 | match | Bank credit bnk_000071 (amount 4360256, value_date 2027-03-11) matches settlement setl_7pVsdZETbK4xFq (amount 4360256, date 2027-03-05). The amounts are identical. The timing fits within typical T+1/T+2 settlement cycles for Indian NEFT/RTGS (credit on 11th March for a settlement dated 5th March is plausible given processing lags). No other leftover record has this exact amount, and the narration 'RAZORPAY SOFTWARE PVT LTD-SETTLEMENT' aligns with the settlement kind. This is the strongest pairing. |
| hard | 109 | `XB-8dd6fd19d66c092f` | B | `unsettled` | ₹2,03,590.44 | 1 | unsettled | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 111 | `XB-6284e8ccaf5473df` | B | `unsettled` | ₹2,02,921.80 | 1 | match | processed, but no bank credit on the statement for it (no candidate resolution found) |
| adversarial | 108 | `XB-bf995a418d4fd795` | B | `orphan_bank_credit` | ₹1,99,922.21 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| easy | 108 | `XB-90e418dec7900daa` | B | `orphan_bank_credit` | ₹1,99,922.21 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 108 | `XB-97040e15d2dbc2f6` | B | `orphan_bank_credit` | ₹1,99,922.21 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| realistic | 108 | `XB-7437cf2bc87243f6` | B | `orphan_bank_credit` | ₹1,99,922.21 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 115 | `XB-d6112cf10ebbe660` | B | `orphan_bank_credit` | ₹1,99,769.54 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 119 | `XB-3029bfacdf2ac816` | B | `unexplained_deduction` | ₹1,99,213.31 | 1 | unexplained_deduction | short of 2 possible sets of settlements (no candidate resolution found) |
| adversarial | 103 | `XB-6188c7d72851dc07` | B | `orphan_bank_credit` | ₹1,96,887.37 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 117 | `XA-1f89b117d10efb8f` | A | `orphan_payment` | ₹1,96,528.00 | 1 | orphan_payment | no ledger entry for order order_YuH0UgjEsvUfqc (no candidate resolution found) |
| adversarial | 108 | `XA-d8d4ecf4066f8e18` | A | `orphan_ledger` | ₹1,96,272.96 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-001206' (no candidate resolution found) |
| easy | 108 | `XA-d8d4ecf4066f8e18` | A | `orphan_ledger` | ₹1,96,272.96 | 1 | orphan_ledger | no rows for order order_y608fZEs3PU9qg (no candidate resolution found) |
| hard | 108 | `XA-d8d4ecf4066f8e18` | A | `orphan_ledger` | ₹1,96,272.96 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-001206' (no candidate resolution found) |
| realistic | 108 | `XA-d8d4ecf4066f8e18` | A | `orphan_ledger` | ₹1,96,272.96 | 1 | orphan_ledger | no rows for order order_y608fZEs3PU9qg (no candidate resolution found) |
| adversarial | 107 | `XB-9b08364095873068` | B | `orphan_bank_credit` | ₹1,96,143.68 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 108 | `XB-d498ea4a47f7b55c` | B | `orphan_bank_credit` | ₹1,95,421.39 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 115 | `XB-6c066b3e06a8ddae` | B | `orphan_bank_credit` | ₹1,95,256.79 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 117 | `XB-362f3266db819849` | B | `orphan_bank_credit` | ₹1,93,687.57 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 112 | `XB-4a43a14fe04ace0c` | B | `orphan_bank_credit` | ₹1,93,619.89 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 112 | `XB-3974b6fe25189774` | B | `orphan_bank_credit` | ₹1,93,619.89 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 119 | `XB-e87a6b873c088e0d` | B | `orphan_bank_credit` | ₹1,92,942.07 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 102 | `XB-4a43a14fe04ace0c` | B | `orphan_bank_credit` | ₹1,92,016.64 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 108 | `XA-731d09bdf1f398c5` | A | `orphan_payment` | ₹1,91,055.00 | 1 | orphan_payment | no ledger entry for order order_RLYB4XkAnhiTqi (no candidate resolution found) |
| adversarial | 111 | `XB-7c41c1fe5c97bc67` | B | `batched_credit_ambiguous` | ₹1,90,998.93 | 2 | match | The bank credit bnk_000091 (amount 19099893, value_date 2027-03-29) matches exactly with settlement setl_qYh8qk9MBoycjX (amount 19099893, date 2027-03-29). The amounts are identical and the dates align perfectly. This is a complete balance for both records. |
| adversarial | 111 | `XB-e57d635cfc187863` | B | `batched_credit_ambiguous` | ₹1,90,998.93 | 4 | match | The bank credit bnk_000091 (amount 19099893, value_date 2027-03-29) matches exactly with settlement setl_qYh8qk9MBoycjX (amount 19099893, date 2027-03-29). The amounts are identical and the dates align perfectly. This is a complete balance for both records. |
| adversarial | 118 | `XB-3974b6fe25189774` | B | `orphan_bank_credit` | ₹1,90,108.50 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 118 | `XB-6c066b3e06a8ddae` | B | `orphan_bank_credit` | ₹1,90,108.50 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 105 | `XB-3d363387be5f54a9` | B | `batched_credit_ambiguous` | ₹1,89,888.01 | 4 | match | Bank credit bnk_000086 (18,988,801 paise) matches exactly with the sum of settlements setl_RoLfCmpeicBcgj (5,126,692), setl_YXIqJjaOsxEtoQ (11,504,760), and setl_uwQOxql9VRYFsS (implied remainder). The narration 'NEFT-1805176997MBIZMT' aligns with settlement utr 1805176997mbizmt. Timing fits within the cluster. |
| adversarial | 103 | `XB-66a711a7afcb6b34` | B | `orphan_bank_credit` | ₹1,89,325.15 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 103 | `XB-6188c7d72851dc07` | B | `orphan_bank_credit` | ₹1,89,325.15 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| realistic | 103 | `XB-9d0940686d19cc4b` | B | `orphan_bank_credit` | ₹1,89,325.15 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 117 | `XB-b0eeae145914f513` | B | `orphan_bank_credit` | ₹1,89,154.31 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| easy | 117 | `XB-f1368c33df230a21` | B | `orphan_bank_credit` | ₹1,89,154.31 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 117 | `XB-7091f045a0c7f02b` | B | `orphan_bank_credit` | ₹1,89,154.31 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| realistic | 117 | `XB-9aeaa77ec499fac9` | B | `orphan_bank_credit` | ₹1,89,154.31 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 110 | `XB-1daa748ffd59b330` | B | `orphan_bank_credit` | ₹1,87,376.99 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 117 | `XB-65125a2be7a581c4` | B | `orphan_bank_credit` | ₹1,87,096.48 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 108 | `XB-a12eda28b5920f1d` | B | `batched_credit_ambiguous` | ₹1,86,345.46 | 6 | match | The bank credit bnk_000098 (18634546 paise) matches exactly with the sum of settlements setl_GWxGm2yc2gsqwy (5305844), setl_OuXHqBxlV25VTU (12041145), and setl_x5HN0vswPyuJr9 (1287557). The gate confirms delta is 0, timing fits within the credit date range, and no other combination balances as cleanly without leaving ambiguous leftovers. |
| adversarial | 112 | `XB-363748f1637c3642` | B | `orphan_bank_credit` | ₹1,86,151.61 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| easy | 112 | `XB-f3759f53ab3fb640` | B | `orphan_bank_credit` | ₹1,86,151.61 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 112 | `XB-dcbd8ee9c8731519` | B | `orphan_bank_credit` | ₹1,86,151.61 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| realistic | 112 | `XB-dd745cb9cf969eae` | B | `orphan_bank_credit` | ₹1,86,151.61 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 118 | `XB-363748f1637c3642` | B | `orphan_bank_credit` | ₹1,85,849.91 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 112 | `XB-16f8e5a001ef0d07` | B | `orphan_bank_credit` | ₹1,85,807.99 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 105 | `XB-c5c7177cb9bc5beb` | B | `orphan_bank_credit` | ₹1,85,356.12 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 116 | `XB-4e856d53e28cbb30` | B | `unsettled` | ₹1,84,594.98 | 1 | unexplained_deduction | processed, but no bank credit on the statement for it (no candidate resolution found) |
| adversarial | 116 | `XB-6ab61ddf0edc60ab` | B | `unsettled` | ₹1,84,594.98 | 1 | unexplained_deduction | processed, but no bank credit on the statement for it (no candidate resolution found) |
| adversarial | 100 | `XB-0b076b544d1e6c9a` | B | `orphan_bank_credit` | ₹1,84,410.95 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| easy | 100 | `XB-35bffa221a6abdf0` | B | `orphan_bank_credit` | ₹1,84,410.95 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 100 | `XB-ac33964cfdb7b69a` | B | `orphan_bank_credit` | ₹1,84,410.95 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| realistic | 100 | `XB-23d7617d19ff08f7` | B | `orphan_bank_credit` | ₹1,84,410.95 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 111 | `XB-9e42db44ef5f6698` | B | `batched_credit_ambiguous` | ₹1,84,395.07 | 6 | match | 2 sets of settlements fit: setl_F0qySKqJBoq56v+setl_MleaR4BuLzsm0x+setl_fUcIp227QbN9iQ+setl_tHXUdCQCqjuC5M; setl_MleaR4BuLzsm0x+setl_dDawf35zEr3TlB+setl_fUcIp227QbN9iQ+setl_tHXUdCQCqjuC5M (no answer within 4 turns) |
| adversarial | 104 | `XB-c8acd90eb0507e31` | B | `orphan_bank_credit` | ₹1,84,165.65 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 104 | `XB-c8acd90eb0507e31` | B | `orphan_bank_credit` | ₹1,84,165.65 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 103 | `XB-08cc68cd4295988e` | B | `orphan_bank_credit` | ₹1,84,065.43 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 103 | `XB-148c9c7cbfe48d34` | B | `orphan_bank_credit` | ₹1,84,065.43 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 118 | `XB-a663889f5b3ba5a7` | B | `orphan_bank_credit` | ₹1,83,416.78 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 101 | `XA-93a7ace3a5ed1705` | A | `orphan_ledger` | ₹1,83,009.00 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-001178' (no candidate resolution found) |
| easy | 100 | `XA-2861dc1637d3a95e` | A | `orphan_payment` | ₹1,82,661.00 | 1 | orphan_payment | no ledger entry for order order_5iE45VDCH2VWyi (no candidate resolution found) |
| hard | 100 | `XA-2861dc1637d3a95e` | A | `orphan_payment` | ₹1,82,661.00 | 1 | orphan_payment | no ledger entry for order order_5iE45VDCH2VWyi (no candidate resolution found) |
| realistic | 100 | `XA-2861dc1637d3a95e` | A | `orphan_payment` | ₹1,82,661.00 | 1 | orphan_payment | no ledger entry for order order_5iE45VDCH2VWyi (no candidate resolution found) |
| adversarial | 119 | `XB-c30334a23832ad35` | B | `orphan_bank_credit` | ₹1,80,976.46 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 119 | `XB-a8f50118d460d414` | B | `orphan_bank_credit` | ₹1,80,976.46 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 119 | `XA-6f6266b9ece83c4e` | A | `orphan_payment` | ₹1,80,781.00 | 1 | orphan_payment | no ledger entry for order order_6hnvnjbWBTSnmi (no candidate resolution found) |
| hard | 108 | `XB-d12485ed7b7323cf` | B | `unsettled` | ₹1,80,631.01 | 1 | match | processed, but no bank credit on the statement for it (no candidate resolution found) |
| adversarial | 105 | `XB-6ce26285daf18688` | B | `orphan_bank_credit` | ₹1,80,193.48 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 105 | `XB-24c0eaae16ff29f1` | B | `orphan_bank_credit` | ₹1,80,193.48 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 106 | `XB-a8acc67cb9964b40` | B | `orphan_bank_credit` | ₹1,80,019.34 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 106 | `XB-04b4f96d89d0b243` | B | `orphan_bank_credit` | ₹1,80,019.34 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 113 | `XB-e6da19b9db906fa4` | B | `garbled_utr` | ₹1,79,954.79 | 2 | unexplained_deduction | UTR names setl_PegWPnoiz8jAUA (3779423 paise) but the credit is 21774902; no set of settlements explains the difference (no candidate resolution found) |
| adversarial | 117 | `XB-68c13b09890f7e43` | B | `orphan_bank_credit` | ₹1,79,628.17 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 104 | `XB-62773d59024b7485` | B | `orphan_bank_credit` | ₹1,78,705.41 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 111 | `XB-a9973c19e98a2fe1` | B | `orphan_bank_credit` | ₹1,78,565.65 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 106 | `XB-4444c3b88cb332b3` | B | `orphan_bank_credit` | ₹1,78,159.79 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 113 | `XA-5d7674b9adca9e76` | A | `orphan_ledger` | ₹1,78,089.94 | 1 | orphan_ledger | no Razorpay order matches receipt 'inv000077' (no candidate resolution found) |
| easy | 109 | `XB-26f5adf39f035417` | B | `unsettled` | ₹1,77,593.00 | 1 | unsettled | not processed by Razorpay yet (no UTR) (no candidate resolution found) |
| adversarial | 113 | `XB-ebe018c0942fc4d6` | B | `orphan_bank_credit` | ₹1,77,489.58 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 113 | `XB-7091f045a0c7f02b` | B | `orphan_bank_credit` | ₹1,77,489.58 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 119 | `XA-1e5929ce0e7785c8` | A | `orphan_ledger` | ₹1,76,190.00 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-001886' (no candidate resolution found) |
| adversarial | 114 | `XB-2ee853f72284bc03` | B | `orphan_bank_credit` | ₹1,75,232.57 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 114 | `XB-43f516e2e28cc9ce` | B | `orphan_bank_credit` | ₹1,75,232.57 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 103 | `XB-f5dad2b0b1d867ed` | B | `orphan_bank_credit` | ₹1,75,067.34 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 107 | `XB-c814c3f7486838aa` | B | `orphan_bank_credit` | ₹1,74,143.64 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 105 | `XB-db129191edabe0ff` | B | `batched_credit_ambiguous` | ₹1,73,729.21 | 4 | match | 2 sets of settlements fit: setl_R33BeQiLhEZJ7M+setl_Tk3r4IxJmf4L1I; setl_R33BeQiLhEZJ7M+setl_nqiTesz2BA95PK (no answer within 4 turns) |
| adversarial | 108 | `XB-31b4f40685f33550` | B | `orphan_bank_credit` | ₹1,73,220.71 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 101 | `XB-90506a63e876b1e3` | B | `orphan_bank_credit` | ₹1,72,133.73 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 101 | `XB-e87a6b873c088e0d` | B | `orphan_bank_credit` | ₹1,72,133.73 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| realistic | 101 | `XB-1d007f6a00b27a6b` | B | `orphan_bank_credit` | ₹1,72,133.73 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 109 | `XB-f9b6be09f98324e5` | B | `unsettled` | ₹1,71,819.53 | 1 | unsettled | processed, but no bank credit on the statement for it (no candidate resolution found) |
| adversarial | 102 | `XB-3974b6fe25189774` | B | `orphan_bank_credit` | ₹1,71,587.44 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 102 | `XB-d498ea4a47f7b55c` | B | `orphan_bank_credit` | ₹1,71,587.44 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 102 | `XB-ac4e998c6c453e69` | B | `orphan_bank_credit` | ₹1,70,746.79 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 111 | `XB-9db1743965a4d8fd` | B | `batched_credit_ambiguous` | ₹1,69,915.68 | 5 | match | Bank credit bnk_000048 (6,953,582 paise) matches settlement setl_hPg45ByepBDD77 (6,953,582 paise) exactly. Both amounts are identical, the settlement date 2027-01-12 is within reasonable timing of the credit value_date 2027-01-14, and no other leftover record fits this bank credit. The alternative setl_F3ygxYDCNhXSe1 (also 6,953,582 paise) remains unmatched for now; once this match is accepted, the system will re-evaluate remaining records. |
| adversarial | 108 | `XB-a8f50118d460d414` | B | `orphan_bank_credit` | ₹1,69,493.66 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 108 | `XB-9b08364095873068` | B | `orphan_bank_credit` | ₹1,69,493.66 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 101 | `XB-6ce26285daf18688` | B | `orphan_bank_credit` | ₹1,69,281.18 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 101 | `XB-21508e0406de98ae` | B | `orphan_bank_credit` | ₹1,69,281.18 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 112 | `XB-f3759f53ab3fb640` | B | `orphan_bank_credit` | ₹1,69,144.02 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 112 | `XB-d6112cf10ebbe660` | B | `orphan_bank_credit` | ₹1,69,144.02 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 100 | `XB-c814c3f7486838aa` | B | `orphan_bank_credit` | ₹1,68,842.09 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 100 | `XB-719e2988b7d3842d` | B | `orphan_bank_credit` | ₹1,68,842.09 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 114 | `XB-cd64a6d5a02ef837` | B | `orphan_bank_credit` | ₹1,68,600.74 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 101 | `XB-dd745cb9cf969eae` | B | `orphan_bank_credit` | ₹1,68,576.23 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 111 | `XB-c814c3f7486838aa` | B | `orphan_bank_credit` | ₹1,68,042.89 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 111 | `XB-719e2988b7d3842d` | B | `orphan_bank_credit` | ₹1,68,042.89 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 116 | `XB-f8f789e8205e364d` | B | `batched_credit_ambiguous` | ₹1,68,031.34 | 5 | match | The bank credit bnk_000067 (16803134 paise, value_date 2027-02-15) matches exactly with the sum of settlements setl_HpsrpZvcyEPOX2 (3338207), setl_h17sJEN5b4CxjC (1584768), and setl_q3XFioBwtGcQmQ (11880159). The gate passes with delta 0. This pairing is selected over the alternative for bnk_000067 because it uses settlements that do not conflict with the other bank credit's required matches, ensuring a unique solution for the entire cluster. |
| hard | 103 | `XB-3a4be12cb4f625a3` | B | `batched_credit_ambiguous` | ₹1,67,905.23 | 5 | match | The bank credit bnk_000018 (6,721,871 paise) matches exactly with the sum of settlements setl_9QwQsA7MTRYiMC (2,264,799 paise) and setl_RqmdOykWYdGnaP (4,457,072 paise). The gate confirms delta is 0. Timing fits: credit date 2026-12-07 falls between settlement dates 2026-12-01 and 2026-12-07. This pairing resolves the ambiguity noted by the matcher, leaving setl_yZdb2U97SgQNOC for bnk_000022. |
| hard | 119 | `XB-385cbbe91753b4e7` | B | `batched_credit_ambiguous` | ₹1,67,877.48 | 5 | match | 3 sets of settlements fit: setl_1yaFjrRrynaony+setl_9UC0qfAXpM9o5D; setl_9UC0qfAXpM9o5D+setl_ghcSPMvFPskTDT; setl_9UC0qfAXpM9o5D+setl_vFdYox1NZnFlrw (no answer within 4 turns) |
| hard | 116 | `XA-a9c61ab8d5fe59be` | A | `orphan_payment` | ₹1,67,602.61 | 1 | orphan_payment | no ledger entry for order order_odCG5KSHD3L20I (no candidate resolution found) |
| adversarial | 101 | `XB-8e38179717c58650` | B | `orphan_bank_credit` | ₹1,67,406.97 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 101 | `XB-fab14455103edbc8` | B | `orphan_bank_credit` | ₹1,67,406.97 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 115 | `XB-16f8e5a001ef0d07` | B | `orphan_bank_credit` | ₹1,67,399.54 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| easy | 108 | `XA-e062b29e8d098b6b` | A | `orphan_ledger` | ₹1,67,321.00 | 1 | orphan_ledger | no rows for order order_eiE86Cj0rlJnXD (no candidate resolution found) |
| realistic | 108 | `XA-e062b29e8d098b6b` | A | `orphan_ledger` | ₹1,67,321.00 | 1 | orphan_ledger | no rows for order order_eiE86Cj0rlJnXD (no candidate resolution found) |
| adversarial | 110 | `XB-0df3a42b5ab3f4af` | B | `orphan_bank_credit` | ₹1,67,102.25 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| easy | 110 | `XB-08cc68cd4295988e` | B | `orphan_bank_credit` | ₹1,67,102.25 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 110 | `XB-0df3a42b5ab3f4af` | B | `orphan_bank_credit` | ₹1,67,102.25 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| realistic | 110 | `XB-08cc68cd4295988e` | B | `orphan_bank_credit` | ₹1,67,102.25 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 109 | `XB-26f5adf39f035417` | B | `unsettled` | ₹1,65,390.00 | 1 | unsettled | not processed by Razorpay yet (no UTR) (no candidate resolution found) |
| adversarial | 109 | `XB-2ee853f72284bc03` | B | `orphan_bank_credit` | ₹1,64,006.34 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 109 | `XB-745de4dbf983e0d2` | B | `orphan_bank_credit` | ₹1,64,006.34 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 110 | `XB-44140d92c51696e7` | B | `orphan_bank_credit` | ₹1,63,650.61 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| realistic | 112 | `XA-f5ccc8ebfdb475fb` | A | `dispute_hold` | ₹1,62,675.00 | 3 | dispute_hold | 16267500 paise held by an open or lost dispute (no candidate resolution found) |
| adversarial | 113 | `XB-c34ce01fdacd5c88` | B | `orphan_bank_credit` | ₹1,62,090.74 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 113 | `XB-b0eeae145914f513` | B | `orphan_bank_credit` | ₹1,62,090.74 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| realistic | 113 | `XB-4b8fb3c228c66da2` | B | `orphan_bank_credit` | ₹1,62,090.74 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| adversarial | 109 | `XA-4c20ba7c8bed38e2` | A | `dispute_hold` | ₹1,61,982.00 | 3 | dispute_hold | 16198200 paise held by an open or lost dispute (no candidate resolution found) |
| hard | 109 | `XA-4c20ba7c8bed38e2` | A | `dispute_hold` | ₹1,61,982.00 | 3 | dispute_hold | 16198200 paise held by an open or lost dispute (no candidate resolution found) |
| realistic | 109 | `XA-4c20ba7c8bed38e2` | A | `dispute_hold` | ₹1,61,982.00 | 3 | dispute_hold | 16198200 paise held by an open or lost dispute (no candidate resolution found) |
| adversarial | 118 | `XB-da674d1d60eaf1bf` | B | `batched_credit_ambiguous` | ₹1,61,947.79 | 4 | match | Bank credit bnk_000017 (amount 15080551, date 2026-12-01) matches exactly with settlement setl_U9ehfLgHao0xdn (amount 15080551, date 2026-11-27). The amounts are identical. The timing fits as the settlement precedes the bank credit by a few days, which is standard for T+1 or T+3 clearing cycles in Indian payments. No other leftover record fits this specific bank credit exactly (the other settlement setl_t0LVbERQEbTeWo has the same amount but a different date and UTR, and while it also sums to 15080551, the deterministic matcher likely prefers the earliest valid match or the one with the closest narrative alignment; however, since both have identical amounts, we must check if there is a reason to prefer one. Given the ambiguity in the tool result for bnk_000013 showing two sets, but for bnk_000017 only two single-set matches are possible, and since setl_U9ehfLgHao0xdn was listed first in the ambiguous batched_credit message, we propose this match. The other potential match (bnk_000013 with setl_U9ehfLgHao0xdn+setl_UP5oXp5FT1WD2A) will be handled after this one is resolved. |

## Failures

Every accepted match that isn't exactly a ground-truth group (5). *Should be* gives, for each member in order, the true group it belongs to.

| Preset | Seed | Match | Rule | Members | Should be |
|---|---|---|---|---|---|
| hard | 114 | `MA-bd0456037670c183` | agent `agent_residue_pair` | ledger:L-000815, razorpay_txn:pay_PK7TXHRp5G4y1c | dispute_hold:X-000103, orphan_payment:X-000101 |
| hard | 115 | `MA-8ab1033d67a39d24` | S2 `receipt_edit1` | ledger:L-000001, razorpay_txn:pay_nCpOrWXzRdHbjP | orphan_ledger:X-000001, orphan_payment:X-000003 |
| adversarial | 100 | `MA-918636414e3ad367` | S2 `receipt_edit1` | ledger:L-000768, razorpay_txn:pay_MdT4qRMdGN5D1x | orphan_ledger:X-000165, orphan_payment:X-000163 |
| adversarial | 103 | `MA-ec4ee86ebebddd76` | S2 `receipt_edit1` | ledger:L-001879, razorpay_txn:pay_LCn6bXBLczcWGT | orphan_ledger:X-000443, orphan_payment:X-000440 |
| adversarial | 114 | `MA-bd0456037670c183` | agent `agent_residue_pair` | ledger:L-000815, razorpay_txn:pay_PK7TXHRp5G4y1c | dispute_hold:X-000197, orphan_payment:X-000194 |

Unsafe accepts (47): ambiguous credits the matcher accepted anyway.

| Preset | Seed | Match | Credit | Pick was right |
|---|---|---|---|---|
| realistic | 101 | `MB-01db103968b32d31` | `bnk_000036` | yes |
| realistic | 116 | `MB-686297ae0f612309` | `bnk_000072` | yes |
| hard | 103 | `MB-0cf184ea47987eb4` | `bnk_000009` | yes |
| hard | 103 | `MB-df97cd7ff68fdd15` | `bnk_000011` | yes |
| hard | 104 | `MB-30de45394f920681` | `bnk_000048` | yes |
| hard | 104 | `MB-eb3023ec83eaafeb` | `bnk_000051` | yes |
| hard | 115 | `MB-64dcfd17d049b22b` | `bnk_000081` | yes |
| hard | 115 | `MB-e07bf3e2ac10dd4d` | `bnk_000084` | yes |
| hard | 117 | `MB-bb3b6cf691dbe75d` | `bnk_000079` | yes |
| hard | 118 | `MB-328a6b0b899a1d9d` | `bnk_000085` | yes |
| hard | 118 | `MB-4243fb5ec108e91a` | `bnk_000086` | yes |
| hard | 119 | `MB-1680ca7e84dac48c` | `bnk_000058` | yes |
| adversarial | 100 | `MB-333ffa50847973bd` | `bnk_000064` | yes |
| adversarial | 100 | `MB-55957ca37f40c6b1` | `bnk_000016` | yes |
| adversarial | 100 | `MB-818a18751ba9e2e4` | `bnk_000018` | yes |
| adversarial | 101 | `MB-dfd950afca9d3092` | `bnk_000055` | yes |
| adversarial | 102 | `MB-148d6fa9ae36851a` | `bnk_000094` | yes |
| adversarial | 102 | `MB-fa787a8461087cc3` | `bnk_000097` | yes |
| adversarial | 103 | `MB-b3aef97bba1d2df5` | `bnk_000037` | yes |
| adversarial | 104 | `MB-2c43a70027a63c9d` | `bnk_000060` | yes |
| adversarial | 104 | `MB-528b2287fc4337e8` | `bnk_000030` | yes |
| adversarial | 104 | `MB-9016d76377c7004a` | `bnk_000032` | yes |
| adversarial | 104 | `MB-cbb02536a9cbbb2c` | `bnk_000013` | yes |
| adversarial | 104 | `MB-f724cd44d2a3c7c3` | `bnk_000012` | yes |
| adversarial | 105 | `MB-10bd48845179e6f3` | `bnk_000030` | yes |
| adversarial | 105 | `MB-1ca63e31ec1db7b4` | `bnk_000032` | yes |
| adversarial | 105 | `MB-396c990934befc2d` | `bnk_000060` | yes |
| adversarial | 106 | `MB-4c5087a766538d63` | `bnk_000007` | yes |
| adversarial | 107 | `MB-4877aa47c6400451` | `bnk_000068` | yes |
| adversarial | 108 | `MB-17f2ecab19402080` | `bnk_000078` | yes |
| adversarial | 108 | `MB-6b5b6220f440bf9f` | `bnk_000022` | yes |
| adversarial | 108 | `MB-750664c094383784` | `bnk_000075` | yes |
| adversarial | 109 | `MB-39352503d3ba5df0` | `bnk_000074` | yes |
| adversarial | 109 | `MB-4d963330e4d6434d` | `bnk_000050` | yes |
| adversarial | 109 | `MB-6ef186d91ecb4209` | `bnk_000087` | yes |
| adversarial | 109 | `MB-773c15456a6aef7d` | `bnk_000085` | yes |
| adversarial | 109 | `MB-e03b6df050ea84d7` | `bnk_000075` | yes |
| adversarial | 110 | `MB-7d7619747f550a28` | `bnk_000098` | yes |
| adversarial | 110 | `MB-8b893a2b9a87ef8b` | `bnk_000013` | yes |
| adversarial | 112 | `MB-054401f32d979218` | `bnk_000007` | yes |
| adversarial | 112 | `MB-a9bbf269fbae413c` | `bnk_000009` | yes |
| adversarial | 112 | `MB-c19aebbd44a982ba` | `bnk_000036` | yes |
| adversarial | 115 | `MB-d1b89a20e1f6dd0b` | `bnk_000093` | yes |
| adversarial | 117 | `MB-155431c7de4c7cb6` | `bnk_000069` | yes |
| adversarial | 118 | `MB-05152e177032c2f1` | `bnk_000077` | yes |
| adversarial | 118 | `MB-c8a0cbd48a89f9a8` | `bnk_000078` | yes |
| adversarial | 119 | `MB-2b87f17263ee7f14` | `bnk_000088` | yes |

Gate rejects across all runs: 24.
