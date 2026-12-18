# Concord eval report `eval_a3577c6f0bb2`

80 datasets: presets easy, realistic, hard, adversarial × seeds 100–119, 2,000 orders each. Deterministic stages only (S1–S3), no agent.

| | |
|---|---|
| Generated | 2026-12-18 05:14 UTC |
| Code / matcher / generator | 0.1.0 / 1 / 5 |
| Match config hash | `011d9367c668225e` |
| Machine | AMD Ryzen 9 8945HS w/ Radeon 780M Graphics, 16 logical CPUs, 15 GB, Windows-11, Python 3.12.13 |

Reproduce with `uv run concord eval --presets easy,realistic,hard,adversarial --seeds 100-119 --n 2000 --max-rows 150`. Every number except timings is identical on a rerun.

## Headline

Precision and recall are over ground-truth groups, match rate over records, all pooled across seeds; *min* is the worst seed. The ceiling is the share of records that belong to a true match; the rest are true exceptions, so a perfect run stops there.

| Preset | Precision (min) | Recall | Match rate (min) | Ceiling | Wrong accepts | Unsafe accepts | ₹ reconciled | ₹ in exceptions | Exceptions / 1k records | Records / s |
|---|---|---|---|---|---|---|---|---|---|---|
| easy | 100.00% (100.00%) | 100.00% | 98.98% (98.67%) | 98.98% | 0 | 0 | ₹30,50,24,725.83 | ₹60,88,779.89 | 9 | 8,289 |
| realistic | 100.00% (100.00%) | 99.88% | 96.30% (95.85%) | 96.41% | 0 | 2 | ₹27,08,44,333.55 | ₹1,21,20,445.96 | 27 | 6,500 |
| hard | 99.99% (99.94%) | 98.76% | 90.67% (89.88%) | 91.83% | 1 | 10 | ₹21,05,39,030.67 | ₹3,10,76,270.55 | 70 | 4,120 |
| adversarial | 99.99% (99.93%) | 94.60% | 80.39% (78.96%) | 84.97% | 2 | 35 | ₹12,67,93,228.40 | ₹5,94,42,730.40 | 150 | 1,895 |

Records/s is end to end (ingest plus all three stages) on one core. ₹ reconciled is the ledger amount of Loop A matches plus the bank credits of Loop B matches; ₹ in exceptions sums each exception's amount at risk.

## By loop

Loop A is ledger ↔ Razorpay rows; Loop B is settlements ↔ bank credits. Exception precision and recall are over records: flagged records that are true exceptions, and true exceptions that were flagged. Category accuracy is over flagged true exceptions.

| Preset | Loop | Precision | Recall | Match rate | Ceiling | Exception precision | Exception recall | Category accuracy | Exceptions | Needs review |
|---|---|---|---|---|---|---|---|---|---|---|
| easy | A | 100.00% | 100.00% | 98.98% | 98.98% | 100.00% | 100.00% | 100.00% | 813 | 0 |
| easy | B | 100.00% | 100.00% | 98.98% | 98.98% | 100.00% | 100.00% | 100.00% | 48 | 0 |
| realistic | A | 100.00% | 99.88% | 96.29% | 96.40% | 96.94% | 100.00% | 99.76% | 2,318 | 0 |
| realistic | B | 100.00% | 100.00% | 96.46% | 96.46% | 100.00% | 100.00% | 100.00% | 119 | 33 |
| hard | A | 99.99% | 98.78% | 90.75% | 91.84% | 88.17% | 99.97% | 98.97% | 6,019 | 0 |
| hard | B | 100.00% | 98.15% | 89.03% | 91.55% | 76.99% | 100.00% | 100.00% | 268 | 76 |
| adversarial | A | 99.99% | 94.81% | 80.77% | 85.04% | 77.74% | 99.96% | 96.76% | 12,745 | 0 |
| adversarial | B | 100.00% | 88.44% | 71.89% | 83.34% | 59.26% | 100.00% | 96.59% | 545 | 117 |

**Unsafe accepts** are Loop B accepts of a bank credit that more than one set of settlements could pay, by the eval's own check (14-day window, no caps borrowed from the matcher), counted even when the pick is right. **Justified abstentions** are true Loop B matches left unmatched because their credit is ambiguous. A credit with more than 40 candidates is too crowded to count and is shown as unchecked, never as safe.

| Preset | Unsafe accepts | Unchecked accepts | Justified abstentions | Unchecked abstentions |
|---|---|---|---|---|
| easy | 0 | 0 | 0 | 0 |
| realistic | 2 | 0 | 0 | 0 |
| hard | 10 | 0 | 17 | 0 |
| adversarial | 35 | 0 | 96 | 0 |

## Ablation

Each step adds one stage to the previous; *time* is the matcher alone, mean per dataset. Run with `--agent` to add the controller agent as a fourth step.

| Preset | S1 | S1+S2 | S1+S2+S3 |
|---|---|---|---|
| easy | 91.71% (100.00%) · 342 ms | 98.98% (100.00%) · 415 ms | 98.98% (100.00%) · 413 ms |
| realistic | 81.31% (100.00%) · 495 ms | 95.53% (100.00%) · 563 ms | 96.30% (100.00%) · 513 ms |
| hard | 61.61% (100.00%) · 755 ms | 89.10% (99.94%) · 923 ms | 90.67% (99.94%) · 943 ms |
| adversarial | 40.09% (100.00%) · 1,609 ms | 78.53% (99.93%) · 2,027 ms | 80.39% (99.93%) · 2,211 ms |

Each cell is the pooled match rate, the worst seed's precision in brackets, and the mean matcher time per dataset.

## Funnel

Records consumed at each stage (summed over seeds), and what was left as exceptions. A rule can fire in a later pass once the records it waited on are consumed, so a stage's count includes those.

| Preset | Loop | Records | S1 | S2 | S3 | Left in exceptions | Ingest issues |
|---|---|---|---|---|---|---|---|
| easy | A | 81,587 | 74,484 | 6,276 | 0 | 827 | 0 |
| easy | B | 4,724 | 4,676 | 0 | 0 | 48 | — |
| realistic | A | 83,138 | 67,874 | 12,185 | 0 | 3,079 | 0 |
| realistic | B | 4,441 | 3,372 | 234 | 678 | 157 | — |
| hard | A | 84,829 | 53,174 | 23,813 | 0 | 7,842 | 0 |
| hard | B | 4,002 | 1,734 | 436 | 1,393 | 439 | — |
| adversarial | A | 84,775 | 35,112 | 33,362 | 0 | 16,301 | 0 |
| adversarial | B | 3,704 | 564 | 446 | 1,653 | 1,041 | — |

Ingest issues (rows ingest couldn't read) are counted once per dataset, on the A row.

## Exception categories

Records per category, pooled over every dataset in the report. *Truth* is ground truth, *flagged* is what the run assigned, *correct* is both. Categories that ground truth never uses (ambiguous matches, say) are true matches the matcher left for review: their precision is 0 by construction.

| Category | Truth | Flagged | Correct | Precision | Recall |
|---|---|---|---|---|---|
| `orphan_payment` | 7,179 | 9,023 | 7,083 | 78.49% | 98.66% |
| `orphan_ledger` | 7,168 | 8,076 | 7,048 | 87.27% | 98.32% |
| `partial_payment` | 4,774 | 5,172 | 4,620 | 89.32% | 96.77% |
| `dispute_hold` | 3,198 | 3,094 | 3,093 | 99.96% | 96.71% |
| `adjustment` | 1,088 | 1,088 | 1,088 | 100.00% | 100.00% |
| `unexplained_deduction` | 600 | 583 | 583 | 100.00% | 97.16% |
| `orphan_bank_credit` | 405 | 417 | 405 | 97.12% | 100.00% |
| `unsettled` | 155 | 190 | 154 | 81.05% | 99.35% |
| `ambiguous_match` | 0 | 1,389 | 0 | 0.00% | — |
| `batched_credit_ambiguous` | 0 | 493 | 0 | 0.00% | — |
| `garbled_utr` | 0 | 2 | 0 | 0.00% | — |
| `missing_utr` | 0 | 3 | 0 | 0.00% | — |
| `overpayment` | 0 | 669 | 0 | 0.00% | — |
| `partial_refund` | 0 | 204 | 0 | 0.00% | — |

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
| `orphan_payment` | 839 | 886 | 839 | 94.69% | 100.00% |
| `orphan_ledger` | 792 | 825 | 791 | 95.87% | 99.87% |
| `partial_payment` | 784 | 788 | 781 | 99.11% | 99.61% |
| `dispute_hold` | 477 | 474 | 474 | 100.00% | 99.37% |
| `adjustment` | 93 | 93 | 93 | 100.00% | 100.00% |
| `unexplained_deduction` | 71 | 71 | 71 | 100.00% | 100.00% |
| `orphan_bank_credit` | 49 | 49 | 49 | 100.00% | 100.00% |
| `unsettled` | 37 | 37 | 37 | 100.00% | 100.00% |
| `ambiguous_match` | 0 | 15 | 0 | 0.00% | — |
| `overpayment` | 0 | 4 | 0 | 0.00% | — |

</details>

<details><summary>hard</summary>

| Category | Truth | Flagged | Correct | Precision | Recall |
|---|---|---|---|---|---|
| `orphan_payment` | 2,001 | 2,390 | 1,994 | 83.43% | 99.65% |
| `orphan_ledger` | 1,969 | 2,185 | 1,946 | 89.06% | 98.83% |
| `partial_payment` | 1,454 | 1,524 | 1,435 | 94.16% | 98.69% |
| `dispute_hold` | 1,179 | 1,158 | 1,158 | 100.00% | 98.21% |
| `adjustment` | 314 | 314 | 314 | 100.00% | 100.00% |
| `unexplained_deduction` | 182 | 182 | 182 | 100.00% | 100.00% |
| `orphan_bank_credit` | 111 | 115 | 111 | 96.52% | 100.00% |
| `unsettled` | 45 | 53 | 45 | 84.90% | 100.00% |
| `ambiguous_match` | 0 | 247 | 0 | 0.00% | — |
| `batched_credit_ambiguous` | 0 | 88 | 0 | 0.00% | — |
| `missing_utr` | 0 | 1 | 0 | 0.00% | — |
| `overpayment` | 0 | 119 | 0 | 0.00% | — |
| `partial_refund` | 0 | 12 | 0 | 0.00% | — |

</details>

<details><summary>adversarial</summary>

| Category | Truth | Flagged | Correct | Precision | Recall |
|---|---|---|---|---|---|
| `orphan_ledger` | 3,988 | 4,647 | 3,892 | 83.75% | 97.59% |
| `orphan_payment` | 3,931 | 5,339 | 3,842 | 71.96% | 97.73% |
| `partial_payment` | 2,536 | 2,860 | 2,404 | 84.05% | 94.79% |
| `dispute_hold` | 1,542 | 1,462 | 1,461 | 99.93% | 94.74% |
| `adjustment` | 681 | 681 | 681 | 100.00% | 100.00% |
| `unexplained_deduction` | 347 | 330 | 330 | 100.00% | 95.10% |
| `orphan_bank_credit` | 217 | 225 | 217 | 96.44% | 100.00% |
| `unsettled` | 53 | 80 | 52 | 65.00% | 98.11% |
| `ambiguous_match` | 0 | 1,127 | 0 | 0.00% | — |
| `batched_credit_ambiguous` | 0 | 405 | 0 | 0.00% | — |
| `garbled_utr` | 0 | 2 | 0 | 0.00% | — |
| `missing_utr` | 0 | 2 | 0 | 0.00% | — |
| `overpayment` | 0 | 546 | 0 | 0.00% | — |
| `partial_refund` | 0 | 192 | 0 | 0.00% | — |

</details>

## Per seed

| Preset | Seed | Records | Precision | Recall | Match rate | Wrong | Unsafe | Exceptions | Match time |
|---|---|---|---|---|---|---|---|---|---|
| easy | 100 | 4,305 | 100.00% | 100.00% | 99.25% | 0 | 0 | 32 | 357 ms |
| easy | 101 | 4,310 | 100.00% | 100.00% | 99.02% | 0 | 0 | 42 | 420 ms |
| easy | 102 | 4,309 | 100.00% | 100.00% | 98.97% | 0 | 0 | 42 | 386 ms |
| easy | 103 | 4,306 | 100.00% | 100.00% | 98.90% | 0 | 0 | 47 | 499 ms |
| easy | 104 | 4,309 | 100.00% | 100.00% | 99.00% | 0 | 0 | 43 | 536 ms |
| easy | 105 | 4,311 | 100.00% | 100.00% | 98.97% | 0 | 0 | 44 | 403 ms |
| easy | 106 | 4,328 | 100.00% | 100.00% | 99.19% | 0 | 0 | 35 | 389 ms |
| easy | 107 | 4,314 | 100.00% | 100.00% | 99.16% | 0 | 0 | 35 | 369 ms |
| easy | 108 | 4,308 | 100.00% | 100.00% | 99.07% | 0 | 0 | 40 | 328 ms |
| easy | 109 | 4,337 | 100.00% | 100.00% | 99.07% | 0 | 0 | 38 | 504 ms |
| easy | 110 | 4,322 | 100.00% | 100.00% | 98.68% | 0 | 0 | 57 | 380 ms |
| easy | 111 | 4,313 | 100.00% | 100.00% | 98.67% | 0 | 0 | 57 | 349 ms |
| easy | 112 | 4,307 | 100.00% | 100.00% | 98.95% | 0 | 0 | 43 | 454 ms |
| easy | 113 | 4,339 | 100.00% | 100.00% | 99.03% | 0 | 0 | 42 | 352 ms |
| easy | 114 | 4,329 | 100.00% | 100.00% | 99.14% | 0 | 0 | 37 | 519 ms |
| easy | 115 | 4,320 | 100.00% | 100.00% | 99.00% | 0 | 0 | 43 | 402 ms |
| easy | 116 | 4,307 | 100.00% | 100.00% | 98.69% | 0 | 0 | 53 | 400 ms |
| easy | 117 | 4,315 | 100.00% | 100.00% | 99.02% | 0 | 0 | 39 | 441 ms |
| easy | 118 | 4,301 | 100.00% | 100.00% | 98.93% | 0 | 0 | 45 | 349 ms |
| easy | 119 | 4,321 | 100.00% | 100.00% | 98.91% | 0 | 0 | 47 | 434 ms |
| realistic | 100 | 4,365 | 100.00% | 99.80% | 96.10% | 0 | 0 | 121 | 644 ms |
| realistic | 101 | 4,381 | 100.00% | 99.94% | 96.37% | 0 | 1 | 126 | 575 ms |
| realistic | 102 | 4,382 | 100.00% | 99.64% | 96.41% | 0 | 0 | 120 | 603 ms |
| realistic | 103 | 4,360 | 100.00% | 99.94% | 96.46% | 0 | 0 | 119 | 449 ms |
| realistic | 104 | 4,369 | 100.00% | 99.94% | 96.01% | 0 | 0 | 126 | 538 ms |
| realistic | 105 | 4,381 | 100.00% | 99.94% | 95.95% | 0 | 0 | 128 | 445 ms |
| realistic | 106 | 4,405 | 100.00% | 100.00% | 96.84% | 0 | 0 | 106 | 458 ms |
| realistic | 107 | 4,340 | 100.00% | 100.00% | 96.91% | 0 | 0 | 103 | 466 ms |
| realistic | 108 | 4,374 | 100.00% | 99.90% | 96.34% | 0 | 0 | 121 | 540 ms |
| realistic | 109 | 4,391 | 100.00% | 99.80% | 95.96% | 0 | 0 | 124 | 541 ms |
| realistic | 110 | 4,399 | 100.00% | 100.00% | 96.04% | 0 | 0 | 136 | 467 ms |
| realistic | 111 | 4,372 | 100.00% | 99.79% | 96.36% | 0 | 0 | 125 | 559 ms |
| realistic | 112 | 4,362 | 100.00% | 99.89% | 95.85% | 0 | 0 | 131 | 490 ms |
| realistic | 113 | 4,409 | 100.00% | 99.95% | 96.68% | 0 | 0 | 108 | 445 ms |
| realistic | 114 | 4,378 | 100.00% | 99.95% | 96.98% | 0 | 0 | 104 | 507 ms |
| realistic | 115 | 4,384 | 100.00% | 99.85% | 96.53% | 0 | 0 | 118 | 493 ms |
| realistic | 116 | 4,377 | 100.00% | 99.79% | 95.91% | 0 | 1 | 138 | 493 ms |
| realistic | 117 | 4,377 | 100.00% | 99.84% | 96.04% | 0 | 0 | 126 | 595 ms |
| realistic | 118 | 4,371 | 100.00% | 99.89% | 96.04% | 0 | 0 | 130 | 484 ms |
| realistic | 119 | 4,402 | 100.00% | 99.84% | 96.22% | 0 | 0 | 127 | 477 ms |
| hard | 100 | 4,423 | 100.00% | 98.65% | 91.20% | 0 | 0 | 292 | 859 ms |
| hard | 101 | 4,454 | 100.00% | 99.40% | 91.44% | 0 | 0 | 295 | 904 ms |
| hard | 102 | 4,433 | 100.00% | 98.41% | 90.27% | 0 | 0 | 330 | 1,143 ms |
| hard | 103 | 4,447 | 100.00% | 98.86% | 90.82% | 0 | 2 | 304 | 900 ms |
| hard | 104 | 4,391 | 100.00% | 98.41% | 90.00% | 0 | 2 | 335 | 746 ms |
| hard | 105 | 4,438 | 100.00% | 98.84% | 90.24% | 0 | 0 | 322 | 923 ms |
| hard | 106 | 4,445 | 100.00% | 98.90% | 90.30% | 0 | 0 | 318 | 1,145 ms |
| hard | 107 | 4,417 | 100.00% | 99.07% | 91.07% | 0 | 0 | 299 | 907 ms |
| hard | 108 | 4,424 | 100.00% | 98.75% | 91.04% | 0 | 0 | 308 | 901 ms |
| hard | 109 | 4,412 | 100.00% | 98.68% | 90.25% | 0 | 0 | 325 | 903 ms |
| hard | 110 | 4,474 | 100.00% | 99.07% | 90.92% | 0 | 0 | 316 | 998 ms |
| hard | 111 | 4,435 | 100.00% | 98.79% | 90.64% | 0 | 0 | 322 | 1,178 ms |
| hard | 112 | 4,432 | 100.00% | 98.51% | 89.93% | 0 | 0 | 340 | 1,076 ms |
| hard | 113 | 4,467 | 100.00% | 98.86% | 90.86% | 0 | 0 | 305 | 857 ms |
| hard | 114 | 4,439 | 100.00% | 99.18% | 91.70% | 0 | 0 | 273 | 850 ms |
| hard | 115 | 4,455 | 99.94% | 98.69% | 91.15% | 1 | 2 | 306 | 934 ms |
| hard | 116 | 4,469 | 100.00% | 98.31% | 90.08% | 0 | 0 | 333 | 946 ms |
| hard | 117 | 4,469 | 100.00% | 98.97% | 91.45% | 0 | 1 | 294 | 908 ms |
| hard | 118 | 4,421 | 100.00% | 98.46% | 89.88% | 0 | 2 | 341 | 948 ms |
| hard | 119 | 4,486 | 100.00% | 98.30% | 90.19% | 0 | 1 | 329 | 839 ms |
| adversarial | 100 | 4,389 | 99.93% | 94.24% | 80.92% | 1 | 3 | 649 | 1,954 ms |
| adversarial | 101 | 4,445 | 100.00% | 95.04% | 81.41% | 0 | 1 | 637 | 2,278 ms |
| adversarial | 102 | 4,402 | 100.00% | 93.42% | 79.48% | 0 | 2 | 698 | 2,146 ms |
| adversarial | 103 | 4,400 | 99.93% | 95.08% | 81.45% | 1 | 1 | 637 | 2,102 ms |
| adversarial | 104 | 4,372 | 100.00% | 95.52% | 81.49% | 0 | 5 | 638 | 1,931 ms |
| adversarial | 105 | 4,436 | 100.00% | 94.60% | 79.91% | 0 | 3 | 665 | 2,339 ms |
| adversarial | 106 | 4,421 | 100.00% | 94.86% | 80.02% | 0 | 1 | 654 | 2,314 ms |
| adversarial | 107 | 4,424 | 100.00% | 94.78% | 80.80% | 0 | 1 | 659 | 1,937 ms |
| adversarial | 108 | 4,408 | 100.00% | 94.38% | 79.65% | 0 | 3 | 676 | 2,268 ms |
| adversarial | 109 | 4,414 | 100.00% | 94.79% | 79.51% | 0 | 5 | 690 | 2,071 ms |
| adversarial | 110 | 4,415 | 100.00% | 95.98% | 81.24% | 0 | 2 | 656 | 2,309 ms |
| adversarial | 111 | 4,441 | 100.00% | 95.04% | 80.29% | 0 | 0 | 659 | 2,248 ms |
| adversarial | 112 | 4,411 | 100.00% | 92.61% | 78.96% | 0 | 3 | 709 | 2,613 ms |
| adversarial | 113 | 4,449 | 100.00% | 94.68% | 80.64% | 0 | 0 | 673 | 2,547 ms |
| adversarial | 114 | 4,450 | 100.00% | 94.86% | 80.76% | 0 | 0 | 634 | 2,131 ms |
| adversarial | 115 | 4,460 | 100.00% | 93.67% | 79.68% | 0 | 1 | 687 | 2,248 ms |
| adversarial | 116 | 4,447 | 100.00% | 94.16% | 79.96% | 0 | 0 | 687 | 2,280 ms |
| adversarial | 117 | 4,441 | 100.00% | 94.96% | 81.06% | 0 | 1 | 652 | 2,091 ms |
| adversarial | 118 | 4,379 | 100.00% | 94.35% | 79.65% | 0 | 2 | 685 | 2,261 ms |
| adversarial | 119 | 4,475 | 100.00% | 94.90% | 81.00% | 0 | 1 | 645 | 2,153 ms |

## Unresolved exceptions

Every exception the runs left for a person: 22,875 in total. 19,001 hold only true exceptions, 3,623 hold only records of true matches the matcher didn't take, and 251 mix records with different truth labels (a true match and an exception, or two exception categories). In all, 2,229 true matches were not accepted; one missed match can leave more than one exception (a ledger entry and its payment, say). *Truth* is a category when every record is a true exception of it, `match` when every record belongs to a true match, otherwise `mixed`.

| Preset | Category | Exceptions | ₹ at risk |
|---|---|---|---|
| easy | `orphan_bank_credit` | 28 | ₹26,03,121.26 |
| easy | `orphan_payment` | 394 | ₹15,76,965.20 |
| easy | `orphan_ledger` | 419 | ₹14,63,435.45 |
| easy | `unsettled` | 20 | ₹4,45,257.98 |
| realistic | `orphan_bank_credit` | 49 | ₹45,24,754.83 |
| realistic | `orphan_ledger` | 825 | ₹26,23,253.43 |
| realistic | `orphan_payment` | 838 | ₹25,89,803.17 |
| realistic | `unsettled` | 37 | ₹9,42,193.95 |
| realistic | `dispute_hold` | 158 | ₹9,19,888.14 |
| realistic | `partial_payment` | 394 | ₹4,93,332.76 |
| realistic | `adjustment` | 93 | ₹9,732.43 |
| realistic | `unexplained_deduction` | 33 | ₹8,470.98 |
| realistic | `ambiguous_match` | 8 | ₹7,612.27 |
| realistic | `overpayment` | 2 | ₹1,404.00 |
| hard | `orphan_bank_credit` | 113 | ₹1,15,85,985.36 |
| hard | `orphan_ledger` | 2,185 | ₹57,34,882.76 |
| hard | `orphan_payment` | 2,190 | ₹56,02,205.33 |
| hard | `batched_credit_ambiguous` | 25 | ₹32,88,786.13 |
| hard | `unsettled` | 53 | ₹19,18,428.44 |
| hard | `dispute_hold` | 386 | ₹14,49,715.78 |
| hard | `partial_payment` | 760 | ₹8,56,629.60 |
| hard | `missing_utr` | 1 | ₹2,65,999.60 |
| hard | `ambiguous_match` | 123 | ₹1,94,313.96 |
| hard | `overpayment` | 57 | ₹1,24,587.85 |
| hard | `adjustment` | 314 | ₹32,149.37 |
| hard | `unexplained_deduction` | 76 | ₹18,768.68 |
| hard | `partial_refund` | 4 | ₹3,817.69 |
| adversarial | `orphan_bank_credit` | 221 | ₹2,22,44,417.76 |
| adversarial | `batched_credit_ambiguous` | 118 | ₹1,13,88,650.91 |
| adversarial | `orphan_ledger` | 4,647 | ₹93,63,298.04 |
| adversarial | `orphan_payment` | 4,690 | ₹81,22,134.05 |
| adversarial | `unsettled` | 80 | ₹23,66,103.28 |
| adversarial | `dispute_hold` | 488 | ₹12,57,643.51 |
| adversarial | `partial_payment` | 1,414 | ₹12,42,171.31 |
| adversarial | `ambiguous_match` | 511 | ₹10,11,343.61 |
| adversarial | `unexplained_deduction` | 123 | ₹9,46,305.79 |
| adversarial | `overpayment` | 252 | ₹8,09,508.99 |
| adversarial | `missing_utr` | 2 | ₹2,42,386.50 |
| adversarial | `partial_refund` | 62 | ₹1,99,282.90 |
| adversarial | `garbled_utr` | 1 | ₹1,79,954.79 |
| adversarial | `adjustment` | 681 | ₹69,528.96 |

The 150 largest by ₹ at risk are below; the other 22,725 are in `report.json` (`runs[].metrics.unresolved`).

| Preset | Seed | Exception | Loop | Category | ₹ at risk | Records | Truth | Diagnosis |
|---|---|---|---|---|---|---|---|---|
| adversarial | 116 | `XB-93e6ef82d3bdf727` | B | `unexplained_deduction` | ₹4,68,167.25 | 1 | unexplained_deduction | short of 3 possible sets of settlements |
| hard | 108 | `XB-73e0505572c93210` | B | `orphan_bank_credit` | ₹3,79,833.67 | 2 | match | its UTR names setl_9wdMc0cbeRAZie, out of window |
| adversarial | 116 | `XB-45b9ca8c9c0ea0cd` | B | `batched_credit_ambiguous` | ₹3,35,720.05 | 4 | match | 2 sets of settlements fit: setl_0meywVaBbzCRvT+setl_j7DbE6oJYpli5e; setl_0meywVaBbzCRvT+setl_vuDMbwbBCQwKTJ |
| hard | 109 | `XB-26f5adf39f035417` | B | `unsettled` | ₹3,35,154.00 | 1 | unsettled | not processed by Razorpay yet (no UTR) |
| realistic | 109 | `XB-26f5adf39f035417` | B | `unsettled` | ₹3,33,727.00 | 1 | unsettled | not processed by Razorpay yet (no UTR) |
| hard | 119 | `XB-bec7aa1f0e1287bf` | B | `batched_credit_ambiguous` | ₹3,28,571.85 | 4 | match | 2 sets of settlements fit: setl_apJP5qVddpWOUA+setl_ghcSPMvFPskTDT; setl_apJP5qVddpWOUA+setl_vFdYox1NZnFlrw |
| adversarial | 107 | `XB-3bd4d6bb8fc99a7d` | B | `batched_credit_ambiguous` | ₹2,91,945.27 | 6 | match | 2 sets of settlements fit: setl_8R36txieYtoctO+setl_9woAbuYyD9Ba30+setl_GIG6tMbmPNJRaS+setl_TQ3PWEjMrsHRcC; setl_8R36txieYtoctO+setl_G94HMJQY8xmkWc+setl_GIG6tMbmPNJRaS+setl_TQ3PWEjMrsHRcC |
| adversarial | 105 | `XB-0b97de00e36608ef` | B | `batched_credit_ambiguous` | ₹2,73,615.83 | 5 | match | one set of settlements fits, but ['bnk_000063', 'bnk_000071'] could also use some of them |
| adversarial | 119 | `XB-994287c042023053` | B | `batched_credit_ambiguous` | ₹2,73,283.07 | 4 | match | 2 sets of settlements fit: setl_4UFHMj5pLJ0lUZ+setl_5WXKFzUiZdLd1q; setl_5WXKFzUiZdLd1q+setl_vA93PkkJS1woIc |
| adversarial | 104 | `XB-31922b1f4181ac87` | B | `batched_credit_ambiguous` | ₹2,66,651.68 | 6 | match | 2 sets of settlements fit: setl_2NsgOLQUtzyGMr+setl_AOJd96yXFeRBbI+setl_t2JS6vbotVMaYd+setl_xHos2WcYGwN59J; setl_2NsgOLQUtzyGMr+setl_EX7UBgfPDvd2Jz+setl_t2JS6vbotVMaYd+setl_xHos2WcYGwN59J |
| hard | 111 | `XB-1efe8c658d47dd8c` | B | `missing_utr` | ₹2,65,999.60 | 1 | match | Razorpay credit with no UTR, and no settlement amount fits |
| hard | 106 | `XB-269ffa0af7ac8f15` | B | `batched_credit_ambiguous` | ₹2,65,361.36 | 4 | match | one set of settlements fits, but ['bnk_000070'] could also use some of them |
| adversarial | 113 | `XB-ad1399aaef6de48e` | B | `batched_credit_ambiguous` | ₹2,55,314.82 | 4 | mixed | 2 sets of settlements fit: setl_0GIry6PKo7LxIo+setl_Hs1T3ObbPN0VZR; setl_0GIry6PKo7LxIo+setl_eBihEoREfvBcbG |
| adversarial | 119 | `XB-268a0af728e6bd61` | B | `batched_credit_ambiguous` | ₹2,36,419.12 | 6 | mixed | 2 sets of settlements fit: setl_g1QjeXgHgLUDpF+setl_hVFj2s4F1QgzL2+setl_n5Q01BbvzaTwNa+setl_zmQagrlyZDjheC; setl_g1QjeXgHgLUDpF+setl_n5Q01BbvzaTwNa+setl_oth9hkfmYe3U8s+setl_zmQagrlyZDjheC |
| adversarial | 105 | `XB-8e1fa3e6b1e17bd9` | B | `batched_credit_ambiguous` | ₹2,32,307.25 | 4 | match | 2 sets of settlements fit: setl_AddO7GyjMUNhsu+setl_o7PGjhdjeqaqSA; setl_NromCZWTLnBEf8+setl_o7PGjhdjeqaqSA |
| adversarial | 116 | `XB-13b2ffdf5a69ccf1` | B | `batched_credit_ambiguous` | ₹2,16,947.11 | 4 | match | 2 sets of settlements fit: setl_SULFg62Lchot19+setl_j7DbE6oJYpli5e; setl_SULFg62Lchot19+setl_vuDMbwbBCQwKTJ |
| adversarial | 103 | `XB-3fbf8fdad89f553e` | B | `batched_credit_ambiguous` | ₹2,15,953.70 | 3 | match | one set of settlements fits, but ['bnk_000069'] could also use some of them |
| adversarial | 115 | `XB-653560ce8b493bff` | B | `batched_credit_ambiguous` | ₹2,10,359.95 | 6 | match | 2 sets of settlements fit: setl_7MW1Z9ycGLYlmw+setl_Dc0SQmTjI9KJuY+setl_j3ZUWv77wdE30w+setl_jUdcCCIZrKwE7B; setl_7MW1Z9ycGLYlmw+setl_hpqjHybhaYxfrI+setl_j3ZUWv77wdE30w+setl_jUdcCCIZrKwE7B |
| adversarial | 111 | `XB-80cd27ec544ffcd6` | B | `batched_credit_ambiguous` | ₹2,06,431.63 | 5 | match | 3 sets of settlements fit: setl_0h23ngugU2R6M5+setl_6mT1IaIxl5wqyq; setl_2TajTwkBCU3jlS+setl_6mT1IaIxl5wqyq; setl_6mT1IaIxl5wqyq+setl_qYh8qk9MBoycjX |
| adversarial | 113 | `XB-62c84a73cfd4aafc` | B | `batched_credit_ambiguous` | ₹2,05,179.85 | 4 | match | one set of settlements fits, but ['bnk_000070', 'bnk_000071'] could also use some of them |
| hard | 109 | `XB-8dd6fd19d66c092f` | B | `unsettled` | ₹2,03,590.44 | 1 | unsettled | processed, but no bank credit on the statement for it |
| hard | 111 | `XB-6284e8ccaf5473df` | B | `unsettled` | ₹2,02,921.80 | 1 | match | processed, but no bank credit on the statement for it |
| adversarial | 108 | `XB-bf995a418d4fd795` | B | `orphan_bank_credit` | ₹1,99,922.21 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| easy | 108 | `XB-90e418dec7900daa` | B | `orphan_bank_credit` | ₹1,99,922.21 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 108 | `XB-97040e15d2dbc2f6` | B | `orphan_bank_credit` | ₹1,99,922.21 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 108 | `XB-7437cf2bc87243f6` | B | `orphan_bank_credit` | ₹1,99,922.21 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 115 | `XB-d6112cf10ebbe660` | B | `orphan_bank_credit` | ₹1,99,769.54 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 119 | `XB-3029bfacdf2ac816` | B | `unexplained_deduction` | ₹1,99,213.31 | 1 | unexplained_deduction | short of 2 possible sets of settlements |
| adversarial | 103 | `XB-6188c7d72851dc07` | B | `orphan_bank_credit` | ₹1,96,887.37 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 117 | `XA-1f89b117d10efb8f` | A | `orphan_payment` | ₹1,96,528.00 | 1 | orphan_payment | no ledger entry for order order_YuH0UgjEsvUfqc |
| adversarial | 108 | `XA-d8d4ecf4066f8e18` | A | `orphan_ledger` | ₹1,96,272.96 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-001206' |
| easy | 108 | `XA-d8d4ecf4066f8e18` | A | `orphan_ledger` | ₹1,96,272.96 | 1 | orphan_ledger | no rows for order order_y608fZEs3PU9qg |
| hard | 108 | `XA-d8d4ecf4066f8e18` | A | `orphan_ledger` | ₹1,96,272.96 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-001206' |
| realistic | 108 | `XA-d8d4ecf4066f8e18` | A | `orphan_ledger` | ₹1,96,272.96 | 1 | orphan_ledger | no rows for order order_y608fZEs3PU9qg |
| adversarial | 107 | `XB-9b08364095873068` | B | `orphan_bank_credit` | ₹1,96,143.68 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 108 | `XB-d498ea4a47f7b55c` | B | `orphan_bank_credit` | ₹1,95,421.39 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 115 | `XB-6c066b3e06a8ddae` | B | `orphan_bank_credit` | ₹1,95,256.79 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 117 | `XB-362f3266db819849` | B | `orphan_bank_credit` | ₹1,93,687.57 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 112 | `XB-4a43a14fe04ace0c` | B | `orphan_bank_credit` | ₹1,93,619.89 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 112 | `XB-3974b6fe25189774` | B | `orphan_bank_credit` | ₹1,93,619.89 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 119 | `XB-e87a6b873c088e0d` | B | `orphan_bank_credit` | ₹1,92,942.07 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 102 | `XB-4a43a14fe04ace0c` | B | `orphan_bank_credit` | ₹1,92,016.64 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 108 | `XA-731d09bdf1f398c5` | A | `orphan_payment` | ₹1,91,055.00 | 1 | orphan_payment | no ledger entry for order order_RLYB4XkAnhiTqi |
| adversarial | 111 | `XB-7c41c1fe5c97bc67` | B | `batched_credit_ambiguous` | ₹1,90,998.93 | 2 | match | one set of settlements fits, but ['bnk_000094', 'bnk_000098'] could also use some of them |
| adversarial | 111 | `XB-e57d635cfc187863` | B | `batched_credit_ambiguous` | ₹1,90,998.93 | 4 | match | 3 sets of settlements fit: setl_0h23ngugU2R6M5; setl_2TajTwkBCU3jlS; setl_qYh8qk9MBoycjX |
| adversarial | 118 | `XB-3974b6fe25189774` | B | `orphan_bank_credit` | ₹1,90,108.50 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 118 | `XB-6c066b3e06a8ddae` | B | `orphan_bank_credit` | ₹1,90,108.50 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 105 | `XB-3d363387be5f54a9` | B | `batched_credit_ambiguous` | ₹1,89,888.01 | 4 | match | one set of settlements fits, but ['bnk_000091'] could also use some of them |
| adversarial | 103 | `XB-66a711a7afcb6b34` | B | `orphan_bank_credit` | ₹1,89,325.15 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 103 | `XB-6188c7d72851dc07` | B | `orphan_bank_credit` | ₹1,89,325.15 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 103 | `XB-9d0940686d19cc4b` | B | `orphan_bank_credit` | ₹1,89,325.15 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 117 | `XB-b0eeae145914f513` | B | `orphan_bank_credit` | ₹1,89,154.31 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| easy | 117 | `XB-f1368c33df230a21` | B | `orphan_bank_credit` | ₹1,89,154.31 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 117 | `XB-7091f045a0c7f02b` | B | `orphan_bank_credit` | ₹1,89,154.31 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 117 | `XB-9aeaa77ec499fac9` | B | `orphan_bank_credit` | ₹1,89,154.31 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 110 | `XB-1daa748ffd59b330` | B | `orphan_bank_credit` | ₹1,87,376.99 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 117 | `XB-65125a2be7a581c4` | B | `orphan_bank_credit` | ₹1,87,096.48 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 108 | `XB-a12eda28b5920f1d` | B | `batched_credit_ambiguous` | ₹1,86,345.46 | 6 | match | 4 sets of settlements fit: setl_GWxGm2yc2gsqwy+setl_OuXHqBxlV25VTU+setl_x5HN0vswPyuJr9; setl_GWxGm2yc2gsqwy+setl_aDGgus0nl7PFOJ+setl_x5HN0vswPyuJr9; setl_OuXHqBxlV25VTU+setl_XQFGlUNRDJsy0L+setl_x5HN0vswPyuJr9; setl_XQFGlUNRDJsy0L+setl_aDGgus0nl7PFOJ+setl_x5HN0vswPyuJr9 |
| adversarial | 112 | `XB-363748f1637c3642` | B | `orphan_bank_credit` | ₹1,86,151.61 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| easy | 112 | `XB-f3759f53ab3fb640` | B | `orphan_bank_credit` | ₹1,86,151.61 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 112 | `XB-dcbd8ee9c8731519` | B | `orphan_bank_credit` | ₹1,86,151.61 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 112 | `XB-dd745cb9cf969eae` | B | `orphan_bank_credit` | ₹1,86,151.61 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 118 | `XB-363748f1637c3642` | B | `orphan_bank_credit` | ₹1,85,849.91 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 112 | `XB-16f8e5a001ef0d07` | B | `orphan_bank_credit` | ₹1,85,807.99 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 105 | `XB-c5c7177cb9bc5beb` | B | `orphan_bank_credit` | ₹1,85,356.12 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 116 | `XB-4e856d53e28cbb30` | B | `unsettled` | ₹1,84,594.98 | 1 | unexplained_deduction | processed, but no bank credit on the statement for it |
| adversarial | 116 | `XB-6ab61ddf0edc60ab` | B | `unsettled` | ₹1,84,594.98 | 1 | unexplained_deduction | processed, but no bank credit on the statement for it |
| adversarial | 100 | `XB-0b076b544d1e6c9a` | B | `orphan_bank_credit` | ₹1,84,410.95 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| easy | 100 | `XB-35bffa221a6abdf0` | B | `orphan_bank_credit` | ₹1,84,410.95 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 100 | `XB-ac33964cfdb7b69a` | B | `orphan_bank_credit` | ₹1,84,410.95 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 100 | `XB-23d7617d19ff08f7` | B | `orphan_bank_credit` | ₹1,84,410.95 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 111 | `XB-9e42db44ef5f6698` | B | `batched_credit_ambiguous` | ₹1,84,395.07 | 6 | match | 2 sets of settlements fit: setl_F0qySKqJBoq56v+setl_MleaR4BuLzsm0x+setl_fUcIp227QbN9iQ+setl_tHXUdCQCqjuC5M; setl_MleaR4BuLzsm0x+setl_dDawf35zEr3TlB+setl_fUcIp227QbN9iQ+setl_tHXUdCQCqjuC5M |
| adversarial | 104 | `XB-c8acd90eb0507e31` | B | `orphan_bank_credit` | ₹1,84,165.65 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 104 | `XB-c8acd90eb0507e31` | B | `orphan_bank_credit` | ₹1,84,165.65 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 103 | `XB-08cc68cd4295988e` | B | `orphan_bank_credit` | ₹1,84,065.43 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 103 | `XB-148c9c7cbfe48d34` | B | `orphan_bank_credit` | ₹1,84,065.43 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 118 | `XB-a663889f5b3ba5a7` | B | `orphan_bank_credit` | ₹1,83,416.78 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 101 | `XA-93a7ace3a5ed1705` | A | `orphan_ledger` | ₹1,83,009.00 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-001178' |
| easy | 100 | `XA-2861dc1637d3a95e` | A | `orphan_payment` | ₹1,82,661.00 | 1 | orphan_payment | no ledger entry for order order_5iE45VDCH2VWyi |
| hard | 100 | `XA-2861dc1637d3a95e` | A | `orphan_payment` | ₹1,82,661.00 | 1 | orphan_payment | no ledger entry for order order_5iE45VDCH2VWyi |
| realistic | 100 | `XA-2861dc1637d3a95e` | A | `orphan_payment` | ₹1,82,661.00 | 1 | orphan_payment | no ledger entry for order order_5iE45VDCH2VWyi |
| adversarial | 119 | `XB-c30334a23832ad35` | B | `orphan_bank_credit` | ₹1,80,976.46 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 119 | `XB-a8f50118d460d414` | B | `orphan_bank_credit` | ₹1,80,976.46 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 119 | `XA-6f6266b9ece83c4e` | A | `orphan_payment` | ₹1,80,781.00 | 1 | orphan_payment | no ledger entry for order order_6hnvnjbWBTSnmi |
| hard | 108 | `XB-d12485ed7b7323cf` | B | `unsettled` | ₹1,80,631.01 | 1 | match | processed, but no bank credit on the statement for it |
| adversarial | 105 | `XB-6ce26285daf18688` | B | `orphan_bank_credit` | ₹1,80,193.48 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 105 | `XB-24c0eaae16ff29f1` | B | `orphan_bank_credit` | ₹1,80,193.48 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 106 | `XB-a8acc67cb9964b40` | B | `orphan_bank_credit` | ₹1,80,019.34 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 106 | `XB-04b4f96d89d0b243` | B | `orphan_bank_credit` | ₹1,80,019.34 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 113 | `XB-e6da19b9db906fa4` | B | `garbled_utr` | ₹1,79,954.79 | 2 | unexplained_deduction | UTR names setl_PegWPnoiz8jAUA (3779423 paise) but the credit is 21774902; no set of settlements explains the difference |
| adversarial | 117 | `XB-68c13b09890f7e43` | B | `orphan_bank_credit` | ₹1,79,628.17 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 104 | `XB-62773d59024b7485` | B | `orphan_bank_credit` | ₹1,78,705.41 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 111 | `XB-a9973c19e98a2fe1` | B | `orphan_bank_credit` | ₹1,78,565.65 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 106 | `XB-4444c3b88cb332b3` | B | `orphan_bank_credit` | ₹1,78,159.79 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 113 | `XA-5d7674b9adca9e76` | A | `orphan_ledger` | ₹1,78,089.94 | 1 | orphan_ledger | no Razorpay order matches receipt 'inv000077' |
| easy | 109 | `XB-26f5adf39f035417` | B | `unsettled` | ₹1,77,593.00 | 1 | unsettled | not processed by Razorpay yet (no UTR) |
| adversarial | 113 | `XB-ebe018c0942fc4d6` | B | `orphan_bank_credit` | ₹1,77,489.58 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 113 | `XB-7091f045a0c7f02b` | B | `orphan_bank_credit` | ₹1,77,489.58 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 119 | `XA-1e5929ce0e7785c8` | A | `orphan_ledger` | ₹1,76,190.00 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-001886' |
| adversarial | 114 | `XB-2ee853f72284bc03` | B | `orphan_bank_credit` | ₹1,75,232.57 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 114 | `XB-43f516e2e28cc9ce` | B | `orphan_bank_credit` | ₹1,75,232.57 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 103 | `XB-f5dad2b0b1d867ed` | B | `orphan_bank_credit` | ₹1,75,067.34 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 107 | `XB-c814c3f7486838aa` | B | `orphan_bank_credit` | ₹1,74,143.64 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 105 | `XB-db129191edabe0ff` | B | `batched_credit_ambiguous` | ₹1,73,729.21 | 4 | match | 2 sets of settlements fit: setl_R33BeQiLhEZJ7M+setl_Tk3r4IxJmf4L1I; setl_R33BeQiLhEZJ7M+setl_nqiTesz2BA95PK |
| adversarial | 108 | `XB-31b4f40685f33550` | B | `orphan_bank_credit` | ₹1,73,220.71 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 101 | `XB-90506a63e876b1e3` | B | `orphan_bank_credit` | ₹1,72,133.73 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 101 | `XB-e87a6b873c088e0d` | B | `orphan_bank_credit` | ₹1,72,133.73 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 101 | `XB-1d007f6a00b27a6b` | B | `orphan_bank_credit` | ₹1,72,133.73 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 109 | `XB-f9b6be09f98324e5` | B | `unsettled` | ₹1,71,819.53 | 1 | unsettled | processed, but no bank credit on the statement for it |
| adversarial | 102 | `XB-3974b6fe25189774` | B | `orphan_bank_credit` | ₹1,71,587.44 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 102 | `XB-d498ea4a47f7b55c` | B | `orphan_bank_credit` | ₹1,71,587.44 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 102 | `XB-ac4e998c6c453e69` | B | `orphan_bank_credit` | ₹1,70,746.79 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 111 | `XB-9db1743965a4d8fd` | B | `batched_credit_ambiguous` | ₹1,69,915.68 | 5 | match | one set of settlements fits, but ['bnk_000048'] could also use some of them |
| adversarial | 108 | `XB-a8f50118d460d414` | B | `orphan_bank_credit` | ₹1,69,493.66 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 108 | `XB-9b08364095873068` | B | `orphan_bank_credit` | ₹1,69,493.66 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 101 | `XB-6ce26285daf18688` | B | `orphan_bank_credit` | ₹1,69,281.18 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 101 | `XB-21508e0406de98ae` | B | `orphan_bank_credit` | ₹1,69,281.18 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 112 | `XB-f3759f53ab3fb640` | B | `orphan_bank_credit` | ₹1,69,144.02 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 112 | `XB-d6112cf10ebbe660` | B | `orphan_bank_credit` | ₹1,69,144.02 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 100 | `XB-c814c3f7486838aa` | B | `orphan_bank_credit` | ₹1,68,842.09 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 100 | `XB-719e2988b7d3842d` | B | `orphan_bank_credit` | ₹1,68,842.09 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 114 | `XB-cd64a6d5a02ef837` | B | `orphan_bank_credit` | ₹1,68,600.74 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 101 | `XB-dd745cb9cf969eae` | B | `orphan_bank_credit` | ₹1,68,576.23 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 111 | `XB-c814c3f7486838aa` | B | `orphan_bank_credit` | ₹1,68,042.89 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 111 | `XB-719e2988b7d3842d` | B | `orphan_bank_credit` | ₹1,68,042.89 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 116 | `XB-f8f789e8205e364d` | B | `batched_credit_ambiguous` | ₹1,68,031.34 | 5 | match | 2 sets of settlements fit: setl_HpsrpZvcyEPOX2+setl_h17sJEN5b4CxjC+setl_q3XFioBwtGcQmQ; setl_IdoRgp2sVmCgDY+setl_h17sJEN5b4CxjC+setl_q3XFioBwtGcQmQ |
| hard | 103 | `XB-3a4be12cb4f625a3` | B | `batched_credit_ambiguous` | ₹1,67,905.23 | 5 | match | one set of settlements fits, but ['bnk_000018'] could also use some of them |
| hard | 119 | `XB-385cbbe91753b4e7` | B | `batched_credit_ambiguous` | ₹1,67,877.48 | 5 | match | 3 sets of settlements fit: setl_1yaFjrRrynaony+setl_9UC0qfAXpM9o5D; setl_9UC0qfAXpM9o5D+setl_ghcSPMvFPskTDT; setl_9UC0qfAXpM9o5D+setl_vFdYox1NZnFlrw |
| hard | 116 | `XA-a9c61ab8d5fe59be` | A | `orphan_payment` | ₹1,67,602.61 | 1 | orphan_payment | no ledger entry for order order_odCG5KSHD3L20I |
| adversarial | 101 | `XB-8e38179717c58650` | B | `orphan_bank_credit` | ₹1,67,406.97 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 101 | `XB-fab14455103edbc8` | B | `orphan_bank_credit` | ₹1,67,406.97 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 115 | `XB-16f8e5a001ef0d07` | B | `orphan_bank_credit` | ₹1,67,399.54 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| easy | 108 | `XA-e062b29e8d098b6b` | A | `orphan_ledger` | ₹1,67,321.00 | 1 | orphan_ledger | no rows for order order_eiE86Cj0rlJnXD |
| realistic | 108 | `XA-e062b29e8d098b6b` | A | `orphan_ledger` | ₹1,67,321.00 | 1 | orphan_ledger | no rows for order order_eiE86Cj0rlJnXD |
| adversarial | 110 | `XB-0df3a42b5ab3f4af` | B | `orphan_bank_credit` | ₹1,67,102.25 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| easy | 110 | `XB-08cc68cd4295988e` | B | `orphan_bank_credit` | ₹1,67,102.25 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 110 | `XB-0df3a42b5ab3f4af` | B | `orphan_bank_credit` | ₹1,67,102.25 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 110 | `XB-08cc68cd4295988e` | B | `orphan_bank_credit` | ₹1,67,102.25 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 109 | `XB-26f5adf39f035417` | B | `unsettled` | ₹1,65,390.00 | 1 | unsettled | not processed by Razorpay yet (no UTR) |
| adversarial | 109 | `XB-2ee853f72284bc03` | B | `orphan_bank_credit` | ₹1,64,006.34 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 109 | `XB-745de4dbf983e0d2` | B | `orphan_bank_credit` | ₹1,64,006.34 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 110 | `XB-44140d92c51696e7` | B | `orphan_bank_credit` | ₹1,63,650.61 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 112 | `XA-f5ccc8ebfdb475fb` | A | `dispute_hold` | ₹1,62,675.00 | 3 | dispute_hold | 16267500 paise held by an open or lost dispute |
| adversarial | 113 | `XB-c34ce01fdacd5c88` | B | `orphan_bank_credit` | ₹1,62,090.74 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 113 | `XB-b0eeae145914f513` | B | `orphan_bank_credit` | ₹1,62,090.74 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 113 | `XB-4b8fb3c228c66da2` | B | `orphan_bank_credit` | ₹1,62,090.74 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 109 | `XA-4c20ba7c8bed38e2` | A | `dispute_hold` | ₹1,61,982.00 | 3 | dispute_hold | 16198200 paise held by an open or lost dispute |
| hard | 109 | `XA-4c20ba7c8bed38e2` | A | `dispute_hold` | ₹1,61,982.00 | 3 | dispute_hold | 16198200 paise held by an open or lost dispute |
| realistic | 109 | `XA-4c20ba7c8bed38e2` | A | `dispute_hold` | ₹1,61,982.00 | 3 | dispute_hold | 16198200 paise held by an open or lost dispute |
| adversarial | 118 | `XB-da674d1d60eaf1bf` | B | `batched_credit_ambiguous` | ₹1,61,947.79 | 4 | match | 2 sets of settlements fit: setl_U9ehfLgHao0xdn+setl_UP5oXp5FT1WD2A; setl_UP5oXp5FT1WD2A+setl_t0LVbERQEbTeWo |

## Failures

Every accepted match that isn't exactly a ground-truth group (3). *Should be* gives, for each member in order, the true group it belongs to.

| Preset | Seed | Match | Rule | Members | Should be |
|---|---|---|---|---|---|
| hard | 115 | `MA-8ab1033d67a39d24` | S2 `receipt_edit1` | ledger:L-000001, razorpay_txn:pay_nCpOrWXzRdHbjP | orphan_ledger:X-000001, orphan_payment:X-000003 |
| adversarial | 100 | `MA-918636414e3ad367` | S2 `receipt_edit1` | ledger:L-000768, razorpay_txn:pay_MdT4qRMdGN5D1x | orphan_ledger:X-000165, orphan_payment:X-000163 |
| adversarial | 103 | `MA-ec4ee86ebebddd76` | S2 `receipt_edit1` | ledger:L-001879, razorpay_txn:pay_LCn6bXBLczcWGT | orphan_ledger:X-000443, orphan_payment:X-000440 |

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

Gate rejects across all runs: 0.
