# Concord eval report `eval_f5483af11aa5`

80 datasets: presets easy, realistic, hard, adversarial × seeds 100–119, 2,000 orders each. Deterministic stages only (S1–S3); the agent joins in Phase 5.

| | |
|---|---|
| Generated | 2026-12-16 12:31 UTC |
| Code / matcher / generator | 0.1.0 / 1 / 4 |
| Match config hash | `011d9367c668225e` |
| Machine | AMD Ryzen 9 8945HS w/ Radeon 780M Graphics, 16 logical CPUs, 15 GB, Windows-11, Python 3.12.13 |

Reproduce with `uv run concord eval --presets easy,realistic,hard,adversarial --seeds 100-119 --n 2000 --max-rows 150`. Every number except timings is identical on a rerun.

## Headline

Precision and recall are over ground-truth groups, match rate over records, all pooled across seeds; *min* is the worst seed. The ceiling is the share of records that belong to a true match; the rest are true exceptions, so a perfect run stops there.

| Preset | Precision (min) | Recall | Match rate (min) | Ceiling | Wrong accepts | Unsafe accepts | ₹ reconciled | ₹ in exceptions | Exceptions / 1k records | Records / s |
|---|---|---|---|---|---|---|---|---|---|---|
| easy | 100.00% (100.00%) | 100.00% | 98.98% (98.67%) | 98.98% | 0 | 0 | ₹30,50,24,725.83 | ₹60,88,779.89 | 9 | 11,168 |
| realistic | 100.00% (100.00%) | 99.88% | 96.29% (95.84%) | 96.40% | 0 | 0 | ₹26,25,90,919.93 | ₹1,21,20,445.96 | 27 | 10,139 |
| hard | 99.99% (99.94%) | 98.82% | 90.74% (89.84%) | 91.80% | 1 | 0 | ₹20,09,03,305.43 | ₹2,76,16,552.44 | 70 | 6,494 |
| adversarial | 99.99% (99.93%) | 94.92% | 80.71% (79.13%) | 84.87% | 2 | 0 | ₹12,01,23,003.61 | ₹4,61,47,231.85 | 149 | 2,961 |

Records/s is end to end (ingest plus all three stages) on one core. ₹ reconciled is the ledger amount of Loop A matches plus the bank credits of Loop B matches; ₹ in exceptions sums each exception's amount at risk.

## By loop

Loop A is ledger ↔ Razorpay rows; Loop B is settlements ↔ bank credits. Exception precision and recall are over records: flagged records that are true exceptions, and true exceptions that were flagged. Category accuracy is over flagged true exceptions.

| Preset | Loop | Precision | Recall | Match rate | Ceiling | Exception precision | Exception recall | Category accuracy | Exceptions | Needs review |
|---|---|---|---|---|---|---|---|---|---|---|
| easy | A | 100.00% | 100.00% | 98.98% | 98.98% | 100.00% | 100.00% | 100.00% | 813 | 0 |
| easy | B | 100.00% | 100.00% | 98.98% | 98.98% | 100.00% | 100.00% | 100.00% | 48 | 0 |
| realistic | A | 100.00% | 99.88% | 96.28% | 96.40% | 96.94% | 100.00% | 99.76% | 2,318 | 0 |
| realistic | B | 100.00% | 100.00% | 96.46% | 96.46% | 100.00% | 100.00% | 100.00% | 119 | 33 |
| hard | A | 99.99% | 98.78% | 90.72% | 91.81% | 88.17% | 99.97% | 98.97% | 6,019 | 0 |
| hard | B | 100.00% | 99.80% | 91.22% | 91.55% | 96.29% | 100.00% | 100.00% | 243 | 76 |
| adversarial | A | 99.99% | 94.76% | 80.63% | 84.93% | 77.75% | 99.96% | 96.77% | 12,744 | 0 |
| adversarial | B | 100.00% | 99.44% | 82.55% | 83.34% | 95.51% | 100.00% | 99.35% | 423 | 123 |

**Unsafe accepts** are Loop B accepts of a bank credit that more than one set of settlements could pay, by the eval's own check (14-day window, no caps borrowed from the matcher), counted even when the pick is right. **Justified abstentions** are true Loop B matches left unmatched because their credit is ambiguous. A credit with more than 40 candidates is too crowded to count and is shown as unchecked, never as safe.

| Preset | Unsafe accepts | Unchecked accepts | Justified abstentions | Unchecked abstentions |
|---|---|---|---|---|
| easy | 0 | 0 | 0 | 0 |
| realistic | 0 | 0 | 0 | 0 |
| hard | 0 | 0 | 0 | 0 |
| adversarial | 0 | 0 | 0 | 0 |

## Ablation

Each step adds one stage to the previous; *time* is the matcher alone, mean per dataset. The agent becomes a fourth step in Phase 5.

| Preset | S1 | S1+S2 | S1+S2+S3 |
|---|---|---|---|
| easy | 91.71% (100.00%) · 263 ms | 98.98% (100.00%) · 287 ms | 98.98% (100.00%) · 305 ms |
| realistic | 81.28% (100.00%) · 305 ms | 95.52% (100.00%) · 346 ms | 96.29% (100.00%) · 339 ms |
| hard | 61.47% (100.00%) · 494 ms | 89.07% (99.94%) · 574 ms | 90.74% (99.94%) · 608 ms |
| adversarial | 39.68% (100.00%) · 1,041 ms | 78.45% (99.93%) · 1,301 ms | 80.71% (99.93%) · 1,388 ms |

Each cell is the pooled match rate, the worst seed's precision in brackets, and the mean matcher time per dataset.

## Funnel

Records consumed at each stage (summed over seeds), and what was left as exceptions. A rule can fire in a later pass once the records it waited on are consumed, so a stage's count includes those.

| Preset | Loop | Records | S1 | S2 | S3 | Left in exceptions | Ingest issues |
|---|---|---|---|---|---|---|---|
| easy | A | 81,587 | 74,484 | 6,276 | 0 | 827 | 0 |
| easy | B | 4,724 | 4,676 | 0 | 0 | 48 | — |
| realistic | A | 82,990 | 67,726 | 12,185 | 0 | 3,079 | 0 |
| realistic | B | 4,441 | 3,372 | 234 | 678 | 157 | — |
| hard | A | 84,507 | 52,852 | 23,813 | 0 | 7,842 | 0 |
| hard | B | 4,002 | 1,734 | 444 | 1,473 | 351 | — |
| adversarial | A | 84,171 | 34,510 | 33,362 | 0 | 16,299 | 0 |
| adversarial | B | 3,704 | 564 | 504 | 1,990 | 646 | — |

Ingest issues (rows ingest couldn't read) are counted once per dataset, on the A row.

## Exception categories

Records per category, pooled over every dataset in the report. *Truth* is ground truth, *flagged* is what the run assigned, *correct* is both. Categories that ground truth never uses (ambiguous matches, say) are true matches the matcher left for review: their precision is 0 by construction.

| Category | Truth | Flagged | Correct | Precision | Recall |
|---|---|---|---|---|---|
| `orphan_payment` | 7,179 | 9,023 | 7,083 | 78.49% | 98.66% |
| `orphan_ledger` | 7,168 | 8,077 | 7,049 | 87.27% | 98.33% |
| `partial_payment` | 4,774 | 5,172 | 4,620 | 89.32% | 96.77% |
| `dispute_hold` | 3,198 | 3,094 | 3,093 | 99.96% | 96.71% |
| `adjustment` | 1,088 | 1,088 | 1,088 | 100.00% | 100.00% |
| `unexplained_deduction` | 600 | 596 | 596 | 100.00% | 99.33% |
| `orphan_bank_credit` | 405 | 417 | 405 | 97.12% | 100.00% |
| `unsettled` | 155 | 186 | 155 | 83.33% | 100.00% |
| `ambiguous_match` | 0 | 1,387 | 0 | 0.00% | — |
| `missing_utr` | 0 | 3 | 0 | 0.00% | — |
| `overpayment` | 0 | 667 | 0 | 0.00% | — |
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
| `missing_utr` | 0 | 1 | 0 | 0.00% | — |
| `overpayment` | 0 | 119 | 0 | 0.00% | — |
| `partial_refund` | 0 | 12 | 0 | 0.00% | — |

</details>

<details><summary>adversarial</summary>

| Category | Truth | Flagged | Correct | Precision | Recall |
|---|---|---|---|---|---|
| `orphan_ledger` | 3,988 | 4,648 | 3,893 | 83.75% | 97.61% |
| `orphan_payment` | 3,931 | 5,339 | 3,842 | 71.96% | 97.73% |
| `partial_payment` | 2,536 | 2,860 | 2,404 | 84.05% | 94.79% |
| `dispute_hold` | 1,542 | 1,462 | 1,461 | 99.93% | 94.74% |
| `adjustment` | 681 | 681 | 681 | 100.00% | 100.00% |
| `unexplained_deduction` | 347 | 343 | 343 | 100.00% | 98.84% |
| `orphan_bank_credit` | 217 | 225 | 217 | 96.44% | 100.00% |
| `unsettled` | 53 | 76 | 53 | 69.73% | 100.00% |
| `ambiguous_match` | 0 | 1,125 | 0 | 0.00% | — |
| `missing_utr` | 0 | 2 | 0 | 0.00% | — |
| `overpayment` | 0 | 544 | 0 | 0.00% | — |
| `partial_refund` | 0 | 192 | 0 | 0.00% | — |

</details>

## Per seed

| Preset | Seed | Records | Precision | Recall | Match rate | Wrong | Unsafe | Exceptions | Match time |
|---|---|---|---|---|---|---|---|---|---|
| easy | 100 | 4,305 | 100.00% | 100.00% | 99.25% | 0 | 0 | 32 | 409 ms |
| easy | 101 | 4,310 | 100.00% | 100.00% | 99.02% | 0 | 0 | 42 | 420 ms |
| easy | 102 | 4,309 | 100.00% | 100.00% | 98.97% | 0 | 0 | 42 | 416 ms |
| easy | 103 | 4,306 | 100.00% | 100.00% | 98.90% | 0 | 0 | 47 | 349 ms |
| easy | 104 | 4,309 | 100.00% | 100.00% | 99.00% | 0 | 0 | 43 | 304 ms |
| easy | 105 | 4,311 | 100.00% | 100.00% | 98.97% | 0 | 0 | 44 | 260 ms |
| easy | 106 | 4,328 | 100.00% | 100.00% | 99.19% | 0 | 0 | 35 | 276 ms |
| easy | 107 | 4,314 | 100.00% | 100.00% | 99.16% | 0 | 0 | 35 | 334 ms |
| easy | 108 | 4,308 | 100.00% | 100.00% | 99.07% | 0 | 0 | 40 | 237 ms |
| easy | 109 | 4,337 | 100.00% | 100.00% | 99.07% | 0 | 0 | 38 | 336 ms |
| easy | 110 | 4,322 | 100.00% | 100.00% | 98.68% | 0 | 0 | 57 | 238 ms |
| easy | 111 | 4,313 | 100.00% | 100.00% | 98.67% | 0 | 0 | 57 | 229 ms |
| easy | 112 | 4,307 | 100.00% | 100.00% | 98.95% | 0 | 0 | 43 | 322 ms |
| easy | 113 | 4,339 | 100.00% | 100.00% | 99.03% | 0 | 0 | 42 | 235 ms |
| easy | 114 | 4,329 | 100.00% | 100.00% | 99.14% | 0 | 0 | 37 | 308 ms |
| easy | 115 | 4,320 | 100.00% | 100.00% | 99.00% | 0 | 0 | 43 | 388 ms |
| easy | 116 | 4,307 | 100.00% | 100.00% | 98.69% | 0 | 0 | 53 | 240 ms |
| easy | 117 | 4,315 | 100.00% | 100.00% | 99.02% | 0 | 0 | 39 | 300 ms |
| easy | 118 | 4,301 | 100.00% | 100.00% | 98.93% | 0 | 0 | 45 | 234 ms |
| easy | 119 | 4,321 | 100.00% | 100.00% | 98.91% | 0 | 0 | 47 | 280 ms |
| realistic | 100 | 4,363 | 100.00% | 99.80% | 96.10% | 0 | 0 | 121 | 381 ms |
| realistic | 101 | 4,365 | 100.00% | 99.94% | 96.35% | 0 | 0 | 126 | 342 ms |
| realistic | 102 | 4,376 | 100.00% | 99.64% | 96.41% | 0 | 0 | 120 | 372 ms |
| realistic | 103 | 4,348 | 100.00% | 99.94% | 96.45% | 0 | 0 | 119 | 357 ms |
| realistic | 104 | 4,359 | 100.00% | 99.94% | 96.00% | 0 | 0 | 126 | 357 ms |
| realistic | 105 | 4,375 | 100.00% | 99.94% | 95.95% | 0 | 0 | 128 | 352 ms |
| realistic | 106 | 4,397 | 100.00% | 100.00% | 96.83% | 0 | 0 | 106 | 366 ms |
| realistic | 107 | 4,340 | 100.00% | 100.00% | 96.91% | 0 | 0 | 103 | 346 ms |
| realistic | 108 | 4,364 | 100.00% | 99.89% | 96.33% | 0 | 0 | 121 | 354 ms |
| realistic | 109 | 4,379 | 100.00% | 99.79% | 95.95% | 0 | 0 | 124 | 343 ms |
| realistic | 110 | 4,391 | 100.00% | 100.00% | 96.03% | 0 | 0 | 136 | 299 ms |
| realistic | 111 | 4,370 | 100.00% | 99.79% | 96.36% | 0 | 0 | 125 | 394 ms |
| realistic | 112 | 4,356 | 100.00% | 99.89% | 95.84% | 0 | 0 | 131 | 320 ms |
| realistic | 113 | 4,401 | 100.00% | 99.95% | 96.68% | 0 | 0 | 108 | 300 ms |
| realistic | 114 | 4,378 | 100.00% | 99.95% | 96.98% | 0 | 0 | 104 | 324 ms |
| realistic | 115 | 4,382 | 100.00% | 99.85% | 96.53% | 0 | 0 | 118 | 293 ms |
| realistic | 116 | 4,365 | 100.00% | 99.79% | 95.89% | 0 | 0 | 138 | 347 ms |
| realistic | 117 | 4,369 | 100.00% | 99.84% | 96.04% | 0 | 0 | 126 | 330 ms |
| realistic | 118 | 4,361 | 100.00% | 99.89% | 96.03% | 0 | 0 | 130 | 303 ms |
| realistic | 119 | 4,392 | 100.00% | 99.84% | 96.22% | 0 | 0 | 127 | 301 ms |
| hard | 100 | 4,405 | 100.00% | 98.64% | 91.16% | 0 | 0 | 292 | 559 ms |
| hard | 101 | 4,430 | 100.00% | 99.50% | 91.60% | 0 | 0 | 293 | 611 ms |
| hard | 102 | 4,423 | 100.00% | 98.40% | 90.25% | 0 | 0 | 330 | 647 ms |
| hard | 103 | 4,419 | 100.00% | 99.18% | 91.26% | 0 | 0 | 298 | 595 ms |
| hard | 104 | 4,373 | 100.00% | 98.40% | 89.96% | 0 | 0 | 335 | 604 ms |
| hard | 105 | 4,420 | 100.00% | 98.95% | 90.38% | 0 | 0 | 320 | 606 ms |
| hard | 106 | 4,427 | 100.00% | 99.00% | 90.42% | 0 | 0 | 316 | 614 ms |
| hard | 107 | 4,405 | 100.00% | 99.07% | 91.05% | 0 | 0 | 299 | 607 ms |
| hard | 108 | 4,402 | 100.00% | 98.74% | 91.00% | 0 | 0 | 308 | 597 ms |
| hard | 109 | 4,400 | 100.00% | 98.79% | 90.38% | 0 | 0 | 323 | 557 ms |
| hard | 110 | 4,460 | 100.00% | 99.07% | 90.89% | 0 | 0 | 316 | 632 ms |
| hard | 111 | 4,427 | 100.00% | 98.90% | 90.78% | 0 | 0 | 320 | 609 ms |
| hard | 112 | 4,422 | 100.00% | 98.50% | 89.91% | 0 | 0 | 340 | 675 ms |
| hard | 113 | 4,455 | 100.00% | 98.96% | 90.95% | 0 | 0 | 303 | 607 ms |
| hard | 114 | 4,439 | 100.00% | 99.18% | 91.70% | 0 | 0 | 273 | 598 ms |
| hard | 115 | 4,437 | 99.94% | 98.69% | 91.12% | 1 | 0 | 306 | 605 ms |
| hard | 116 | 4,447 | 100.00% | 98.51% | 90.35% | 0 | 0 | 329 | 599 ms |
| hard | 117 | 4,447 | 100.00% | 98.97% | 91.40% | 0 | 0 | 294 | 599 ms |
| hard | 118 | 4,401 | 100.00% | 98.45% | 89.84% | 0 | 0 | 341 | 633 ms |
| hard | 119 | 4,470 | 100.00% | 98.46% | 90.35% | 0 | 0 | 326 | 622 ms |
| adversarial | 100 | 4,359 | 99.93% | 94.44% | 81.02% | 1 | 0 | 645 | 1,279 ms |
| adversarial | 101 | 4,417 | 100.00% | 95.24% | 81.63% | 0 | 0 | 633 | 1,463 ms |
| adversarial | 102 | 4,370 | 100.00% | 93.61% | 79.58% | 0 | 0 | 694 | 1,419 ms |
| adversarial | 103 | 4,366 | 99.93% | 95.78% | 82.20% | 1 | 0 | 625 | 1,339 ms |
| adversarial | 104 | 4,338 | 100.00% | 95.60% | 81.51% | 0 | 0 | 636 | 1,232 ms |
| adversarial | 105 | 4,408 | 100.00% | 95.31% | 80.67% | 0 | 0 | 653 | 1,355 ms |
| adversarial | 106 | 4,389 | 100.00% | 95.37% | 80.58% | 0 | 0 | 645 | 1,408 ms |
| adversarial | 107 | 4,400 | 100.00% | 95.00% | 81.06% | 0 | 0 | 655 | 1,284 ms |
| adversarial | 108 | 4,364 | 100.00% | 94.75% | 80.01% | 0 | 0 | 669 | 1,378 ms |
| adversarial | 109 | 4,382 | 100.00% | 95.00% | 79.75% | 0 | 0 | 686 | 1,296 ms |
| adversarial | 110 | 4,387 | 100.00% | 95.94% | 81.12% | 0 | 0 | 656 | 1,559 ms |
| adversarial | 111 | 4,413 | 100.00% | 95.44% | 80.69% | 0 | 0 | 652 | 1,334 ms |
| adversarial | 112 | 4,385 | 100.00% | 92.80% | 79.13% | 0 | 0 | 705 | 1,526 ms |
| adversarial | 113 | 4,417 | 100.00% | 95.13% | 81.14% | 0 | 0 | 662 | 1,410 ms |
| adversarial | 114 | 4,422 | 100.00% | 95.00% | 80.91% | 0 | 0 | 631 | 1,463 ms |
| adversarial | 115 | 4,426 | 100.00% | 94.23% | 80.25% | 0 | 0 | 674 | 1,384 ms |
| adversarial | 116 | 4,417 | 100.00% | 94.74% | 80.46% | 0 | 0 | 674 | 1,441 ms |
| adversarial | 117 | 4,409 | 100.00% | 95.16% | 81.28% | 0 | 0 | 649 | 1,345 ms |
| adversarial | 118 | 4,357 | 100.00% | 94.57% | 79.84% | 0 | 0 | 681 | 1,543 ms |
| adversarial | 119 | 4,449 | 100.00% | 95.30% | 81.38% | 0 | 0 | 642 | 1,320 ms |

## Unresolved exceptions

Every exception the runs left for a person: 22,727 in total. 18,998 hold only true exceptions, 3,489 hold only records of true matches the matcher didn't take, and 240 mix records with different truth labels (a true match and an exception, or two exception categories). In all, 2,085 true matches were not accepted; one missed match can leave more than one exception (a ledger entry and its payment, say). *Truth* is a category when every record is a true exception of it, `match` when every record belongs to a true match, otherwise `mixed`.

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
| hard | `orphan_bank_credit` | 113 | ₹1,14,28,942.04 |
| hard | `orphan_ledger` | 2,185 | ₹57,34,882.76 |
| hard | `orphan_payment` | 2,190 | ₹56,02,205.33 |
| hard | `unsettled` | 53 | ₹19,04,539.78 |
| hard | `dispute_hold` | 386 | ₹14,49,715.78 |
| hard | `partial_payment` | 760 | ₹8,56,629.60 |
| hard | `missing_utr` | 1 | ₹2,65,999.60 |
| hard | `ambiguous_match` | 123 | ₹1,94,313.96 |
| hard | `overpayment` | 57 | ₹1,24,587.85 |
| hard | `adjustment` | 314 | ₹32,149.37 |
| hard | `unexplained_deduction` | 76 | ₹18,768.68 |
| hard | `partial_refund` | 4 | ₹3,817.69 |
| adversarial | `orphan_bank_credit` | 221 | ₹2,21,98,778.01 |
| adversarial | `orphan_ledger` | 4,648 | ₹93,65,193.04 |
| adversarial | `orphan_payment` | 4,690 | ₹81,22,134.05 |
| adversarial | `unsettled` | 76 | ₹15,89,175.73 |
| adversarial | `dispute_hold` | 488 | ₹12,57,643.51 |
| adversarial | `partial_payment` | 1,414 | ₹12,42,171.31 |
| adversarial | `ambiguous_match` | 510 | ₹10,09,063.40 |
| adversarial | `overpayment` | 251 | ₹8,09,123.78 |
| adversarial | `missing_utr` | 2 | ₹2,17,748.44 |
| adversarial | `partial_refund` | 62 | ₹1,99,282.90 |
| adversarial | `adjustment` | 681 | ₹69,528.96 |
| adversarial | `unexplained_deduction` | 124 | ₹67,388.72 |

The 150 largest by ₹ at risk are below; the other 22,577 are in `report.json` (`runs[].metrics.unresolved`).

| Preset | Seed | Exception | Loop | Category | ₹ at risk | Records | Truth | Diagnosis |
|---|---|---|---|---|---|---|---|---|
| hard | 109 | `XB-26f5adf39f035417` | B | `unsettled` | ₹3,35,154.00 | 1 | unsettled | not processed by Razorpay yet (no UTR) |
| realistic | 109 | `XB-26f5adf39f035417` | B | `unsettled` | ₹3,33,727.00 | 1 | unsettled | not processed by Razorpay yet (no UTR) |
| hard | 108 | `XB-73e0505572c93210` | B | `orphan_bank_credit` | ₹2,92,040.20 | 2 | match | its UTR names setl_9wdMc0cbeRAZie, out of window |
| hard | 111 | `XB-1efe8c658d47dd8c` | B | `missing_utr` | ₹2,65,999.60 | 1 | match | Razorpay credit with no UTR, and no settlement amount fits |
| hard | 109 | `XB-8dd6fd19d66c092f` | B | `unsettled` | ₹2,03,590.44 | 1 | unsettled | processed, but no bank credit on the statement for it |
| hard | 111 | `XB-6284e8ccaf5473df` | B | `unsettled` | ₹2,02,921.80 | 1 | match | processed, but no bank credit on the statement for it |
| adversarial | 108 | `XB-bf995a418d4fd795` | B | `orphan_bank_credit` | ₹1,99,922.21 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| easy | 108 | `XB-90e418dec7900daa` | B | `orphan_bank_credit` | ₹1,99,922.21 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 108 | `XB-97040e15d2dbc2f6` | B | `orphan_bank_credit` | ₹1,99,922.21 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 108 | `XB-7437cf2bc87243f6` | B | `orphan_bank_credit` | ₹1,99,922.21 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 115 | `XB-d6112cf10ebbe660` | B | `orphan_bank_credit` | ₹1,99,769.54 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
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
| adversarial | 118 | `XB-3974b6fe25189774` | B | `orphan_bank_credit` | ₹1,90,108.50 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 118 | `XB-6c066b3e06a8ddae` | B | `orphan_bank_credit` | ₹1,90,108.50 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 103 | `XB-66a711a7afcb6b34` | B | `orphan_bank_credit` | ₹1,89,325.15 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 103 | `XB-6188c7d72851dc07` | B | `orphan_bank_credit` | ₹1,89,325.15 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 103 | `XB-9d0940686d19cc4b` | B | `orphan_bank_credit` | ₹1,89,325.15 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 117 | `XB-b0eeae145914f513` | B | `orphan_bank_credit` | ₹1,89,154.31 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| easy | 117 | `XB-f1368c33df230a21` | B | `orphan_bank_credit` | ₹1,89,154.31 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 117 | `XB-7091f045a0c7f02b` | B | `orphan_bank_credit` | ₹1,89,154.31 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 117 | `XB-9aeaa77ec499fac9` | B | `orphan_bank_credit` | ₹1,89,154.31 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 110 | `XB-1daa748ffd59b330` | B | `orphan_bank_credit` | ₹1,87,376.99 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 117 | `XB-65125a2be7a581c4` | B | `orphan_bank_credit` | ₹1,87,096.48 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 112 | `XB-363748f1637c3642` | B | `orphan_bank_credit` | ₹1,86,151.61 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| easy | 112 | `XB-f3759f53ab3fb640` | B | `orphan_bank_credit` | ₹1,86,151.61 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 112 | `XB-dcbd8ee9c8731519` | B | `orphan_bank_credit` | ₹1,86,151.61 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 112 | `XB-dd745cb9cf969eae` | B | `orphan_bank_credit` | ₹1,86,151.61 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 118 | `XB-363748f1637c3642` | B | `orphan_bank_credit` | ₹1,85,849.91 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 112 | `XB-16f8e5a001ef0d07` | B | `orphan_bank_credit` | ₹1,85,807.99 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 105 | `XB-c5c7177cb9bc5beb` | B | `orphan_bank_credit` | ₹1,85,356.12 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 100 | `XB-0b076b544d1e6c9a` | B | `orphan_bank_credit` | ₹1,84,410.95 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| easy | 100 | `XB-35bffa221a6abdf0` | B | `orphan_bank_credit` | ₹1,84,410.95 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 100 | `XB-ac33964cfdb7b69a` | B | `orphan_bank_credit` | ₹1,84,410.95 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 100 | `XB-23d7617d19ff08f7` | B | `orphan_bank_credit` | ₹1,84,410.95 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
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
| adversarial | 108 | `XB-31b4f40685f33550` | B | `orphan_bank_credit` | ₹1,73,220.71 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 101 | `XB-90506a63e876b1e3` | B | `orphan_bank_credit` | ₹1,72,133.73 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 101 | `XB-e87a6b873c088e0d` | B | `orphan_bank_credit` | ₹1,72,133.73 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 101 | `XB-1d007f6a00b27a6b` | B | `orphan_bank_credit` | ₹1,72,133.73 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 102 | `XB-3974b6fe25189774` | B | `orphan_bank_credit` | ₹1,71,587.44 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 102 | `XB-d498ea4a47f7b55c` | B | `orphan_bank_credit` | ₹1,71,587.44 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 102 | `XB-ac4e998c6c453e69` | B | `orphan_bank_credit` | ₹1,70,746.79 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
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
| adversarial | 114 | `XA-decd490bbdb78e2e` | A | `orphan_ledger` | ₹1,60,196.00 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-000714' |
| adversarial | 119 | `XB-0d7d08fdbb60c675` | B | `orphan_bank_credit` | ₹1,59,934.49 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| easy | 119 | `XB-49458f6239845e46` | B | `orphan_bank_credit` | ₹1,59,934.49 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 119 | `XB-9b08364095873068` | B | `orphan_bank_credit` | ₹1,59,934.49 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 119 | `XB-b8aa842956aa2295` | B | `orphan_bank_credit` | ₹1,59,934.49 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 112 | `XB-68c13b09890f7e43` | B | `orphan_bank_credit` | ₹1,59,614.88 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 112 | `XB-1daa748ffd59b330` | B | `orphan_bank_credit` | ₹1,59,614.88 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 112 | `XB-9a50a6ae0693b371` | B | `orphan_bank_credit` | ₹1,59,614.88 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 118 | `XA-e0a2326fa50c7253` | A | `orphan_payment` | ₹1,57,873.00 | 1 | orphan_payment | no ledger entry for order order_eSkB0zFgnvVF1f |
| adversarial | 113 | `XB-87284d1c5392a81e` | B | `orphan_bank_credit` | ₹1,57,310.53 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 102 | `XB-24c0eaae16ff29f1` | B | `orphan_bank_credit` | ₹1,56,117.29 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 102 | `XB-ac33964cfdb7b69a` | B | `orphan_bank_credit` | ₹1,56,117.29 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 110 | `XB-c415c37c46600dc8` | B | `orphan_bank_credit` | ₹1,56,061.28 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 110 | `XB-1daa748ffd59b330` | B | `orphan_bank_credit` | ₹1,56,061.28 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 105 | `XB-d498ea4a47f7b55c` | B | `orphan_bank_credit` | ₹1,55,373.45 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| easy | 105 | `XB-ac33964cfdb7b69a` | B | `orphan_bank_credit` | ₹1,55,373.45 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 105 | `XB-a663889f5b3ba5a7` | B | `orphan_bank_credit` | ₹1,55,373.45 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 105 | `XB-a9973c19e98a2fe1` | B | `orphan_bank_credit` | ₹1,55,373.45 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 107 | `XB-e87a6b873c088e0d` | B | `orphan_bank_credit` | ₹1,53,610.20 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 107 | `XB-fb2337fee52295b4` | B | `orphan_bank_credit` | ₹1,53,610.20 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 107 | `XB-1d007f6a00b27a6b` | B | `orphan_bank_credit` | ₹1,53,610.20 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 106 | `XB-9d0940686d19cc4b` | B | `orphan_bank_credit` | ₹1,52,927.40 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 111 | `XA-8aa273c4a3781f50` | A | `orphan_ledger` | ₹1,51,540.00 | 1 | orphan_ledger | no rows for order order_D9m2gg1RRFeMk4 |
| adversarial | 113 | `XB-f3759f53ab3fb640` | B | `orphan_bank_credit` | ₹1,50,006.25 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 109 | `XB-97040e15d2dbc2f6` | B | `orphan_bank_credit` | ₹1,47,526.56 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 109 | `XB-5b700b0f6e4be17d` | B | `orphan_bank_credit` | ₹1,47,526.56 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| realistic | 109 | `XB-c94af64052e80ea2` | B | `orphan_bank_credit` | ₹1,47,526.56 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 104 | `XB-c30334a23832ad35` | B | `orphan_bank_credit` | ₹1,47,430.51 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 110 | `XB-f5dad2b0b1d867ed` | B | `orphan_bank_credit` | ₹1,47,270.45 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| adversarial | 104 | `XB-23b7c1fc4905f23e` | B | `unsettled` | ₹1,45,652.56 | 1 | unsettled | processed, but no bank credit on the statement for it |
| adversarial | 108 | `XB-a663889f5b3ba5a7` | B | `orphan_bank_credit` | ₹1,44,392.51 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits |
| hard | 113 | `XA-82ae264c13491eef` | A | `dispute_hold` | ₹1,44,381.00 | 3 | dispute_hold | 14438100 paise held by an open or lost dispute |

## Failures

Every accepted match that isn't exactly a ground-truth group (3). *Should be* gives, for each member in order, the true group it belongs to.

| Preset | Seed | Match | Rule | Members | Should be |
|---|---|---|---|---|---|
| hard | 115 | `MA-8ab1033d67a39d24` | S2 `receipt_edit1` | ledger:L-000001, razorpay_txn:pay_nCpOrWXzRdHbjP | orphan_ledger:X-000001, orphan_payment:X-000003 |
| adversarial | 100 | `MA-918636414e3ad367` | S2 `receipt_edit1` | ledger:L-000768, razorpay_txn:pay_MdT4qRMdGN5D1x | orphan_ledger:X-000165, orphan_payment:X-000163 |
| adversarial | 103 | `MA-ec4ee86ebebddd76` | S2 `receipt_edit1` | ledger:L-001879, razorpay_txn:pay_LCn6bXBLczcWGT | orphan_ledger:X-000443, orphan_payment:X-000440 |

No accept was unsafe.

Gate rejects across all runs: 0.
