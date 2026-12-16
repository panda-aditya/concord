# Concord eval report `eval_5d1e81b45c49`

20 datasets: presets hard × seeds 100–119, 2,000 orders each. Deterministic stages (S1–S3), then the controller agent on what they left (model `ollama:qwen3.5:9b`).

| | |
|---|---|
| Generated | 2026-12-16 22:46 UTC |
| Code / matcher / generator | 0.1.0 / 1 / 5 |
| Match config hash | `011d9367c668225e` |
| Agent / policy / model | 2 / `494023df2950e46f` / `ollama:qwen3.5:9b` |
| Machine | AMD Ryzen 9 8945HS w/ Radeon 780M Graphics, 16 logical CPUs, 15 GB, Windows-11, Python 3.12.13 |

Reproduce with `uv run concord eval --presets hard --seeds 100-119 --n 2000 --agent`. Every number except timings is identical on a rerun (the agent's model replies come from the reply cache; add `--llm-replay` to refuse fresh calls).

## Headline

Precision and recall are over ground-truth groups, match rate over records, all pooled across seeds; *min* is the worst seed. The ceiling is the share of records that belong to a true match; the rest are true exceptions, so a perfect run stops there.

| Preset | Precision (min) | Recall | Match rate (min) | Ceiling | Wrong accepts | Unsafe accepts | ₹ reconciled | ₹ in exceptions | Exceptions / 1k records | Records / s |
|---|---|---|---|---|---|---|---|---|---|---|
| hard | 99.99% (99.94%) | 99.79% | 91.58% (90.96%) | 91.83% | 2 | 10 | ₹21,10,02,662.63 | ₹3,03,07,231.87 | 63 | 34 |

Records/s is end to end (ingest plus all three stages, plus the agent and its model calls) on one core. ₹ reconciled is the ledger amount of Loop A matches plus the bank credits of Loop B matches; ₹ in exceptions sums each exception's amount at risk.

## By loop

Loop A is ledger ↔ Razorpay rows; Loop B is settlements ↔ bank credits. Exception precision and recall are over records: flagged records that are true exceptions, and true exceptions that were flagged. Category accuracy is over flagged true exceptions.

| Preset | Loop | Precision | Recall | Match rate | Ceiling | Exception precision | Exception recall | Category accuracy | Exceptions | Needs review |
|---|---|---|---|---|---|---|---|---|---|---|
| hard | A | 99.99% | 99.86% | 91.70% | 91.84% | 98.27% | 99.94% | 99.32% | 5,377 | 5,377 |
| hard | B | 100.00% | 98.15% | 89.03% | 91.55% | 76.99% | 100.00% | 100.00% | 268 | 259 |

**Unsafe accepts** are Loop B accepts of a bank credit that more than one set of settlements could pay, by the eval's own check (14-day window, no caps borrowed from the matcher), counted even when the pick is right. **Justified abstentions** are true Loop B matches left unmatched because their credit is ambiguous. A credit with more than 40 candidates is too crowded to count and is shown as unchecked, never as safe.

| Preset | Unsafe accepts | Unchecked accepts | Justified abstentions | Unchecked abstentions |
|---|---|---|---|---|
| hard | 10 | 0 | 17 | 0 |

## Ablation

Each step adds one stage to the previous; *time* is the matcher alone, mean per dataset, plus the agent (model calls included) for the agent step.

| Preset | S1 | S1+S2 | S1+S2+S3 | S1+S2+S3+agent |
|---|---|---|---|---|
| hard | 61.61% (100.00%) · 555 ms | 89.10% (99.94%) · 638 ms | 90.67% (99.94%) · 659 ms | 91.58% (99.94%) · 129,746 ms |

Each cell is the pooled match rate, the worst seed's precision in brackets, and the mean matcher time per dataset.

## Agent

The controller agent works on the clusters of exceptions the matcher left. It sends a cluster to the model only when the deterministic search finds a candidate resolution for it; the rest go to review with the matcher's diagnosis. *Auto-resolved* matches passed the gate and the policy (ADR-022). *False accepts* are auto-resolutions that aren't exactly a ground-truth group; the false-accept rate is false accepts over auto-resolutions. *Gate rejects* are agent proposals the gate blocked. *Declined* counts clusters where the evidence allowed an auto-resolution but the model asked for review.

| Preset | Clusters | Sent to model | Auto-resolved | False accepts (rate) | Gate rejects | Declined | Left for review | Budget hits | Invalid replies | Mean steps | Model calls (fresh / cached) | Agent time |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| hard | 5,990 | 412 | 380 | 1 (0.26%) | 3 | 0 | 5,606 | 4 | 2 | 1.15 | 445 / 0 | 129,087 ms |

Mean steps is model turns plus tool calls per cluster sent to the model. Agent time is the mean per dataset, model calls included; cached replies cost almost nothing, so it depends on how many calls were fresh.

## Funnel

Records consumed at each stage (summed over seeds), and what was left as exceptions. A rule can fire in a later pass once the records it waited on are consumed, so a stage's count includes those.

| Preset | Loop | Records | S1 | S2 | S3 | Agent | Left in exceptions | Ingest issues |
|---|---|---|---|---|---|---|---|---|
| hard | A | 84,829 | 53,174 | 23,813 | 0 | 808 | 7,034 | 0 |
| hard | B | 4,002 | 1,734 | 436 | 1,393 | 0 | 439 | — |

Ingest issues (rows ingest couldn't read) are counted once per dataset, on the A row.

## Exception categories

Records per category, pooled over every dataset in the report. *Truth* is ground truth, *flagged* is what the run assigned, *correct* is both. Categories that ground truth never uses (ambiguous matches, say) are true matches the matcher left for review: their precision is 0 by construction.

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

## Per seed

| Preset | Seed | Records | Precision | Recall | Match rate | Wrong | Unsafe | Exceptions | Match time |
|---|---|---|---|---|---|---|---|---|---|
| hard | 100 | 4,423 | 100.00% | 99.94% | 92.31% | 0 | 0 | 250 | 602 ms |
| hard | 101 | 4,454 | 100.00% | 99.83% | 91.85% | 0 | 0 | 280 | 653 ms |
| hard | 102 | 4,433 | 100.00% | 99.83% | 91.49% | 0 | 0 | 286 | 699 ms |
| hard | 103 | 4,447 | 100.00% | 99.45% | 91.36% | 0 | 2 | 286 | 785 ms |
| hard | 104 | 4,391 | 100.00% | 99.83% | 91.25% | 0 | 2 | 292 | 658 ms |
| hard | 105 | 4,438 | 100.00% | 99.67% | 90.96% | 0 | 0 | 295 | 732 ms |
| hard | 106 | 4,445 | 100.00% | 99.78% | 91.13% | 0 | 0 | 291 | 647 ms |
| hard | 107 | 4,417 | 100.00% | 99.78% | 91.69% | 0 | 0 | 276 | 613 ms |
| hard | 108 | 4,424 | 100.00% | 99.78% | 91.95% | 0 | 0 | 274 | 626 ms |
| hard | 109 | 4,412 | 100.00% | 99.83% | 91.25% | 0 | 0 | 289 | 625 ms |
| hard | 110 | 4,474 | 100.00% | 99.94% | 91.70% | 0 | 0 | 289 | 660 ms |
| hard | 111 | 4,435 | 100.00% | 99.83% | 91.52% | 0 | 0 | 291 | 655 ms |
| hard | 112 | 4,432 | 100.00% | 99.83% | 91.04% | 0 | 0 | 299 | 729 ms |
| hard | 113 | 4,467 | 100.00% | 99.78% | 91.76% | 0 | 0 | 277 | 647 ms |
| hard | 114 | 4,439 | 99.94% | 99.94% | 92.45% | 1 | 0 | 249 | 675 ms |
| hard | 115 | 4,455 | 99.94% | 99.94% | 92.32% | 1 | 2 | 267 | 616 ms |
| hard | 116 | 4,469 | 100.00% | 99.45% | 91.04% | 0 | 0 | 299 | 598 ms |
| hard | 117 | 4,469 | 100.00% | 99.89% | 92.25% | 0 | 1 | 265 | 634 ms |
| hard | 118 | 4,421 | 100.00% | 99.83% | 91.06% | 0 | 2 | 300 | 661 ms |
| hard | 119 | 4,486 | 100.00% | 99.61% | 91.28% | 0 | 1 | 290 | 668 ms |

## Unresolved exceptions

Every exception the runs left for a person: 5,645 in total. 5,514 hold only true exceptions, 130 hold only records of true matches the matcher didn't take, and 1 mix records with different truth labels (a true match and an exception, or two exception categories). In all, 76 true matches were not accepted; one missed match can leave more than one exception (a ledger entry and its payment, say). *Truth* is a category when every record is a true exception of it, `match` when every record belongs to a true match, otherwise `mixed`.

| Preset | Category | Exceptions | ₹ at risk |
|---|---|---|---|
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

The 200 largest by ₹ at risk are below; the other 5,445 are in `report.json` (`runs[].metrics.unresolved`).

| Preset | Seed | Exception | Loop | Category | ₹ at risk | Records | Truth | Diagnosis |
|---|---|---|---|---|---|---|---|---|
| hard | 108 | `XB-73e0505572c93210` | B | `orphan_bank_credit` | ₹3,79,833.67 | 2 | match | its UTR names setl_9wdMc0cbeRAZie, out of window (no candidate resolution found) |
| hard | 109 | `XB-26f5adf39f035417` | B | `unsettled` | ₹3,35,154.00 | 1 | unsettled | not processed by Razorpay yet (no UTR) (no candidate resolution found) |
| hard | 119 | `XB-bec7aa1f0e1287bf` | B | `batched_credit_ambiguous` | ₹3,28,571.85 | 4 | match | 2 sets of settlements fit: setl_apJP5qVddpWOUA+setl_ghcSPMvFPskTDT; setl_apJP5qVddpWOUA+setl_vFdYox1NZnFlrw (no answer within 4 turns) |
| hard | 111 | `XB-1efe8c658d47dd8c` | B | `missing_utr` | ₹2,65,999.60 | 1 | match | Razorpay credit with no UTR, and no settlement amount fits (no candidate resolution found) |
| hard | 106 | `XB-269ffa0af7ac8f15` | B | `batched_credit_ambiguous` | ₹2,65,361.36 | 4 | match | The bank credit bnk_000066 (26,536,136 paise) matches exactly with the sum of settlements setl_ZPbW402HEx4rFi (12,177,502), setl_p9GhTZ5JI58Jz1 (1,293,691), and setl_qjSslFyx7SJUt6 (13,064,943). The gate confirms delta=0. This pairing is unique for bnk_000066 as the other potential subset for this credit was not found. The remaining records (bnk_000070 and its two settlement options) will be addressed in a subsequent turn. |
| hard | 109 | `XB-8dd6fd19d66c092f` | B | `unsettled` | ₹2,03,590.44 | 1 | unsettled | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 111 | `XB-6284e8ccaf5473df` | B | `unsettled` | ₹2,02,921.80 | 1 | match | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 108 | `XB-97040e15d2dbc2f6` | B | `orphan_bank_credit` | ₹1,99,922.21 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 117 | `XA-1f89b117d10efb8f` | A | `orphan_payment` | ₹1,96,528.00 | 1 | orphan_payment | no ledger entry for order order_YuH0UgjEsvUfqc (no candidate resolution found) |
| hard | 108 | `XA-d8d4ecf4066f8e18` | A | `orphan_ledger` | ₹1,96,272.96 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-001206' (no candidate resolution found) |
| hard | 112 | `XB-3974b6fe25189774` | B | `orphan_bank_credit` | ₹1,93,619.89 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 118 | `XB-6c066b3e06a8ddae` | B | `orphan_bank_credit` | ₹1,90,108.50 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 105 | `XB-3d363387be5f54a9` | B | `batched_credit_ambiguous` | ₹1,89,888.01 | 4 | match | Bank credit bnk_000086 (18,988,801 paise) matches exactly with the sum of settlements setl_RoLfCmpeicBcgj (5,126,692), setl_YXIqJjaOsxEtoQ (11,504,760), and setl_uwQOxql9VRYFsS (implied remainder). The narration 'NEFT-1805176997MBIZMT' aligns with settlement utr 1805176997mbizmt. Timing fits within the cluster. |
| hard | 103 | `XB-6188c7d72851dc07` | B | `orphan_bank_credit` | ₹1,89,325.15 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 117 | `XB-7091f045a0c7f02b` | B | `orphan_bank_credit` | ₹1,89,154.31 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 112 | `XB-dcbd8ee9c8731519` | B | `orphan_bank_credit` | ₹1,86,151.61 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 100 | `XB-ac33964cfdb7b69a` | B | `orphan_bank_credit` | ₹1,84,410.95 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 104 | `XB-c8acd90eb0507e31` | B | `orphan_bank_credit` | ₹1,84,165.65 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 103 | `XB-148c9c7cbfe48d34` | B | `orphan_bank_credit` | ₹1,84,065.43 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 100 | `XA-2861dc1637d3a95e` | A | `orphan_payment` | ₹1,82,661.00 | 1 | orphan_payment | no ledger entry for order order_5iE45VDCH2VWyi (no candidate resolution found) |
| hard | 119 | `XB-a8f50118d460d414` | B | `orphan_bank_credit` | ₹1,80,976.46 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 108 | `XB-d12485ed7b7323cf` | B | `unsettled` | ₹1,80,631.01 | 1 | match | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 105 | `XB-24c0eaae16ff29f1` | B | `orphan_bank_credit` | ₹1,80,193.48 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 106 | `XB-04b4f96d89d0b243` | B | `orphan_bank_credit` | ₹1,80,019.34 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 113 | `XB-7091f045a0c7f02b` | B | `orphan_bank_credit` | ₹1,77,489.58 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 114 | `XB-43f516e2e28cc9ce` | B | `orphan_bank_credit` | ₹1,75,232.57 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 101 | `XB-e87a6b873c088e0d` | B | `orphan_bank_credit` | ₹1,72,133.73 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 102 | `XB-d498ea4a47f7b55c` | B | `orphan_bank_credit` | ₹1,71,587.44 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 111 | `XB-9db1743965a4d8fd` | B | `batched_credit_ambiguous` | ₹1,69,915.68 | 5 | match | Bank credit bnk_000048 (6,953,582 paise) matches settlement setl_hPg45ByepBDD77 (6,953,582 paise) exactly. Both amounts are identical, the settlement date 2027-01-12 is within reasonable timing of the credit value_date 2027-01-14, and no other leftover record fits this bank credit. The alternative setl_F3ygxYDCNhXSe1 (also 6,953,582 paise) remains unmatched for now; once this match is accepted, the system will re-evaluate remaining records. |
| hard | 108 | `XB-9b08364095873068` | B | `orphan_bank_credit` | ₹1,69,493.66 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 101 | `XB-21508e0406de98ae` | B | `orphan_bank_credit` | ₹1,69,281.18 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 112 | `XB-d6112cf10ebbe660` | B | `orphan_bank_credit` | ₹1,69,144.02 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 100 | `XB-719e2988b7d3842d` | B | `orphan_bank_credit` | ₹1,68,842.09 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 111 | `XB-719e2988b7d3842d` | B | `orphan_bank_credit` | ₹1,68,042.89 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 116 | `XB-f8f789e8205e364d` | B | `batched_credit_ambiguous` | ₹1,68,031.34 | 5 | match | The bank credit bnk_000067 (16803134 paise, value_date 2027-02-15) matches exactly with the sum of settlements setl_HpsrpZvcyEPOX2 (3338207), setl_h17sJEN5b4CxjC (1584768), and setl_q3XFioBwtGcQmQ (11880159). The gate passes with delta 0. This pairing is selected over the alternative for bnk_000067 because it uses settlements that do not conflict with the other bank credit's required matches, ensuring a unique solution for the entire cluster. |
| hard | 103 | `XB-3a4be12cb4f625a3` | B | `batched_credit_ambiguous` | ₹1,67,905.23 | 5 | match | The bank credit bnk_000018 (6,721,871 paise) matches exactly with the sum of settlements setl_9QwQsA7MTRYiMC (2,264,799 paise) and setl_RqmdOykWYdGnaP (4,457,072 paise). The gate confirms delta is 0. Timing fits: credit date 2026-12-07 falls between settlement dates 2026-12-01 and 2026-12-07. This pairing resolves the ambiguity noted by the matcher, leaving setl_yZdb2U97SgQNOC for bnk_000022. |
| hard | 119 | `XB-385cbbe91753b4e7` | B | `batched_credit_ambiguous` | ₹1,67,877.48 | 5 | match | 3 sets of settlements fit: setl_1yaFjrRrynaony+setl_9UC0qfAXpM9o5D; setl_9UC0qfAXpM9o5D+setl_ghcSPMvFPskTDT; setl_9UC0qfAXpM9o5D+setl_vFdYox1NZnFlrw (no answer within 4 turns) |
| hard | 116 | `XA-a9c61ab8d5fe59be` | A | `orphan_payment` | ₹1,67,602.61 | 1 | orphan_payment | no ledger entry for order order_odCG5KSHD3L20I (no candidate resolution found) |
| hard | 101 | `XB-fab14455103edbc8` | B | `orphan_bank_credit` | ₹1,67,406.97 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 110 | `XB-0df3a42b5ab3f4af` | B | `orphan_bank_credit` | ₹1,67,102.25 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 109 | `XB-745de4dbf983e0d2` | B | `orphan_bank_credit` | ₹1,64,006.34 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 113 | `XB-b0eeae145914f513` | B | `orphan_bank_credit` | ₹1,62,090.74 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 109 | `XA-4c20ba7c8bed38e2` | A | `dispute_hold` | ₹1,61,982.00 | 3 | dispute_hold | 16198200 paise held by an open or lost dispute (no candidate resolution found) |
| hard | 105 | `XB-2d35b3d77b459ce0` | B | `batched_credit_ambiguous` | ₹1,61,890.69 | 5 | match | Bank credit bnk_000086 (18,988,801 paise) matches exactly with the sum of settlements setl_RoLfCmpeicBcgj (5,126,692), setl_YXIqJjaOsxEtoQ (11,504,760), and setl_uwQOxql9VRYFsS (implied remainder). The narration 'NEFT-1805176997MBIZMT' aligns with settlement utr 1805176997mbizmt. Timing fits within the cluster. |
| hard | 119 | `XB-e046cfc6e73040ed` | B | `batched_credit_ambiguous` | ₹1,61,541.84 | 5 | match | 3 sets of settlements fit: setl_1yaFjrRrynaony+setl_kSIh4hjZcruzkc; setl_ghcSPMvFPskTDT+setl_kSIh4hjZcruzkc; setl_kSIh4hjZcruzkc+setl_vFdYox1NZnFlrw (no answer within 4 turns) |
| hard | 119 | `XB-9b08364095873068` | B | `orphan_bank_credit` | ₹1,59,934.49 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 112 | `XB-1daa748ffd59b330` | B | `orphan_bank_credit` | ₹1,59,614.88 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 117 | `XB-e58cc188531ccbd3` | B | `orphan_bank_credit` | ₹1,56,139.83 | 2 | match | its UTR names setl_tspxfznCyH3I0k, out of window (no candidate resolution found) |
| hard | 102 | `XB-ac33964cfdb7b69a` | B | `orphan_bank_credit` | ₹1,56,117.29 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 110 | `XB-1daa748ffd59b330` | B | `orphan_bank_credit` | ₹1,56,061.28 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 105 | `XB-a663889f5b3ba5a7` | B | `orphan_bank_credit` | ₹1,55,373.45 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 107 | `XB-fb2337fee52295b4` | B | `orphan_bank_credit` | ₹1,53,610.20 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 111 | `XA-8aa273c4a3781f50` | A | `orphan_ledger` | ₹1,51,540.00 | 1 | orphan_ledger | no rows for order order_D9m2gg1RRFeMk4 (no candidate resolution found) |
| hard | 106 | `XB-0cca2b358571edb2` | B | `batched_credit_ambiguous` | ₹1,48,721.15 | 4 | match | The bank credit bnk_000066 (26,536,136 paise) matches exactly with the sum of settlements setl_ZPbW402HEx4rFi (12,177,502), setl_p9GhTZ5JI58Jz1 (1,293,691), and setl_qjSslFyx7SJUt6 (13,064,943). The gate confirms delta=0. This pairing is unique for bnk_000066 as the other potential subset for this credit was not found. The remaining records (bnk_000070 and its two settlement options) will be addressed in a subsequent turn. |
| hard | 116 | `XB-d069087e253571c8` | B | `batched_credit_ambiguous` | ₹1,48,529.85 | 6 | match | The bank credit bnk_000067 (16803134 paise, value_date 2027-02-15) matches exactly with the sum of settlements setl_HpsrpZvcyEPOX2 (3338207), setl_h17sJEN5b4CxjC (1584768), and setl_q3XFioBwtGcQmQ (11880159). The gate passes with delta 0. This pairing is selected over the alternative for bnk_000067 because it uses settlements that do not conflict with the other bank credit's required matches, ensuring a unique solution for the entire cluster. |
| hard | 109 | `XB-5b700b0f6e4be17d` | B | `orphan_bank_credit` | ₹1,47,526.56 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 113 | `XA-82ae264c13491eef` | A | `dispute_hold` | ₹1,44,381.00 | 3 | dispute_hold | 14438100 paise held by an open or lost dispute (no candidate resolution found) |
| hard | 107 | `XB-f3759f53ab3fb640` | B | `orphan_bank_credit` | ₹1,44,251.32 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 110 | `XB-531b2ee6cf86d035` | B | `orphan_bank_credit` | ₹1,43,886.69 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 115 | `XB-6c066b3e06a8ddae` | B | `orphan_bank_credit` | ₹1,43,116.23 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 104 | `XB-ebe018c0942fc4d6` | B | `orphan_bank_credit` | ₹1,41,194.60 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 117 | `XA-01694497e4fe8882` | A | `orphan_payment` | ₹1,38,930.00 | 3 | orphan_payment | no ledger entry for order order_gVsppSUYAAu4Ly (no candidate resolution found) |
| hard | 101 | `XB-87284d1c5392a81e` | B | `orphan_bank_credit` | ₹1,36,727.59 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 108 | `XB-68c13b09890f7e43` | B | `orphan_bank_credit` | ₹1,35,689.81 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 109 | `XB-d477d28441aa9d3b` | B | `orphan_bank_credit` | ₹1,35,344.04 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 113 | `XA-a54ad20f6a5393e4` | A | `orphan_ledger` | ₹1,34,589.00 | 1 | orphan_ledger | no rows for order order_me9mqcJYoBHgnN (no candidate resolution found) |
| hard | 116 | `XB-2e310c24d08e7e96` | B | `batched_credit_ambiguous` | ₹1,34,235.32 | 3 | match | one set of settlements fits, but ['bnk_000088'] could also use some of them (no answer within 4 turns) |
| hard | 116 | `XA-66b28ad88faa0fb5` | A | `orphan_ledger` | ₹1,32,938.93 | 1 | orphan_ledger | no rows for order order_vp5GrTYT1Zl0k0 (no candidate resolution found) |
| hard | 103 | `XB-79b9b7881f433fb4` | B | `batched_credit_ambiguous` | ₹1,29,159.73 | 5 | match | 2 sets of settlements fit: setl_L2bvriqpaERbC9+setl_vruneRkUvwh3QY+setl_zON7nPHdcqFL4S; setl_uFYkqyslBIRnHJ+setl_vruneRkUvwh3QY+setl_zON7nPHdcqFL4S (no answer within 4 turns) |
| hard | 104 | `XB-8a508a7784ff7ebc` | B | `orphan_bank_credit` | ₹1,28,831.81 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 103 | `XB-d78020b88066488e` | B | `batched_credit_ambiguous` | ₹1,26,017.80 | 4 | match | one set of settlements fits, but ['bnk_000043'] could also use some of them (no answer within 4 turns) |
| hard | 101 | `XB-f486b5c6d4ba7d0b` | B | `batched_credit_ambiguous` | ₹1,24,455.22 | 5 | match | Bank credit bnk_000028 (10,280,290) matches exactly with settlements setl_8DpuAyTifyHX1Y (3,117,149), setl_fJh7q0kcjlGiJk (1,894,785), and setl_fUd86R9QPrRi2Y (5,268,356). The sum is 10,280,290. Timing fits: settlements dated 2026-12-22, 2026-12-18, and 2026-12-21 are consistent with the credit value date of 2026-12-24. Narration contains UTR '1797577285HQKUPK' which matches setl_fJh7q0kcjlGiJk's UTR. This pairing is preferred over the alternative involving setl_k7OQOMbJ01jDBA because it aligns with the specific UTR reference in the bank credit narration. |
| hard | 103 | `XB-c4a639abc7f387d3` | B | `orphan_bank_credit` | ₹1,23,596.58 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 102 | `XB-ac4e998c6c453e69` | B | `orphan_bank_credit` | ₹1,22,901.24 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 109 | `XB-200ffd0e04a833af` | B | `orphan_bank_credit` | ₹1,22,755.71 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 116 | `XA-a9ff373fb065ca5a` | A | `orphan_ledger` | ₹1,22,409.00 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-000073' (no candidate resolution found) |
| hard | 103 | `XB-3ae3e255f855cc10` | B | `orphan_bank_credit` | ₹1,21,869.77 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 115 | `XB-d6112cf10ebbe660` | B | `orphan_bank_credit` | ₹1,21,182.53 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 107 | `XB-a9973c19e98a2fe1` | B | `orphan_bank_credit` | ₹1,19,730.17 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 104 | `XA-e9d4ac68a3351be0` | A | `orphan_ledger` | ₹1,19,674.00 | 1 | orphan_ledger | no rows for order order_5rkRPmrOPJz9kM (no candidate resolution found) |
| hard | 119 | `XB-6cd74a0e646f9e38` | B | `orphan_bank_credit` | ₹1,19,515.76 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 110 | `XB-a8f50118d460d414` | B | `orphan_bank_credit` | ₹1,17,416.23 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 105 | `XB-90e418dec7900daa` | B | `orphan_bank_credit` | ₹1,16,003.58 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 118 | `XA-f2de7fc567c572ad` | A | `partial_payment` | ₹1,15,992.00 | 2 | partial_payment | paid 7732800 of 19332000 paise (no candidate resolution found) |
| hard | 109 | `XB-fab14455103edbc8` | B | `orphan_bank_credit` | ₹1,15,444.27 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 114 | `XB-cd64a6d5a02ef837` | B | `orphan_bank_credit` | ₹1,15,384.53 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 103 | `XB-60f35630c383e5f6` | B | `batched_credit_ambiguous` | ₹1,14,022.72 | 5 | match | Bank credit bnk_000097 (6498590 paise, dated 2027-03-26) matches exactly with settlement setl_5CnAbcGiHHThjl (6498590 paise, dated 2027-03-24). The amounts are identical and the timing is consistent (settlement date prior to credit value date). This resolves one of the ambiguous credits leaving the other complex batch for review. |
| hard | 117 | `XB-2ee853f72284bc03` | B | `orphan_bank_credit` | ₹1,13,850.50 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 115 | `XA-d519ca8707aaf4a1` | A | `orphan_payment` | ₹1,12,932.11 | 1 | orphan_payment | no ledger entry for order order_TbSwKtdvyHDFtx (no candidate resolution found) |
| hard | 107 | `XA-8514e6c5b26c9a5d` | A | `orphan_ledger` | ₹1,10,977.00 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-001198' (no candidate resolution found) |
| hard | 100 | `XB-d1b4960a50bd8212` | B | `orphan_bank_credit` | ₹1,08,939.83 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 115 | `XA-8db6df7935711643` | A | `dispute_hold` | ₹1,08,428.00 | 3 | dispute_hold | 10842800 paise held by an open or lost dispute (no candidate resolution found) |
| hard | 110 | `XB-44140d92c51696e7` | B | `orphan_bank_credit` | ₹1,08,210.12 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 102 | `XB-4f545744988b7c02` | B | `orphan_bank_credit` | ₹1,07,703.51 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 100 | `XB-62773d59024b7485` | B | `orphan_bank_credit` | ₹1,05,993.81 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 107 | `XB-a8f50118d460d414` | B | `orphan_bank_credit` | ₹1,04,839.00 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 115 | `XB-d52f41b343b9622c` | B | `unsettled` | ₹1,03,018.91 | 1 | unsettled | not processed by Razorpay yet (no UTR) (no candidate resolution found) |
| hard | 101 | `XB-b6377a77e7d05317` | B | `batched_credit_ambiguous` | ₹1,02,802.90 | 5 | match | Bank credit bnk_000028 (10,280,290) matches exactly with settlements setl_8DpuAyTifyHX1Y (3,117,149), setl_fJh7q0kcjlGiJk (1,894,785), and setl_fUd86R9QPrRi2Y (5,268,356). The sum is 10,280,290. Timing fits: settlements dated 2026-12-22, 2026-12-18, and 2026-12-21 are consistent with the credit value date of 2026-12-24. Narration contains UTR '1797577285HQKUPK' which matches setl_fJh7q0kcjlGiJk's UTR. This pairing is preferred over the alternative involving setl_k7OQOMbJ01jDBA because it aligns with the specific UTR reference in the bank credit narration. |
| hard | 100 | `XA-f71bf4a35de7eb38` | A | `dispute_hold` | ₹1,02,061.00 | 3 | dispute_hold | 10206100 paise held by an open or lost dispute (no candidate resolution found) |
| hard | 113 | `XB-745de4dbf983e0d2` | B | `orphan_bank_credit` | ₹1,01,766.04 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 114 | `XA-5a926ef792b23d33` | A | `orphan_payment` | ₹1,01,319.00 | 1 | orphan_payment | no ledger entry for order order_XbN63PsW0G04yd (no candidate resolution found) |
| hard | 109 | `XB-7a1bd5ba009a0023` | B | `batched_credit_ambiguous` | ₹96,562.49 | 4 | match | The bank credit bnk_000067 (amount 5981608) matches exactly with the sum of settlements setl_6WDRBkNs0MvoBr (4310229) and setl_xX0bqSxn1QVu5r (1671379). The gate passes with delta 0. Timing fits: credit value_date 2027-02-09 aligns with settlement dates 2027-02-08 and 2027-02-03. This pairing is deterministic and leaves no ambiguity. |
| hard | 112 | `XB-dd745cb9cf969eae` | B | `orphan_bank_credit` | ₹93,178.93 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 111 | `XB-4b8fb3c228c66da2` | B | `orphan_bank_credit` | ₹92,425.59 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 104 | `XB-df1da8d9c66f25a7` | B | `orphan_bank_credit` | ₹91,464.60 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 105 | `XB-7091f045a0c7f02b` | B | `orphan_bank_credit` | ₹91,452.38 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 116 | `XB-ac4e998c6c453e69` | B | `orphan_bank_credit` | ₹90,893.10 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 112 | `XB-8e38179717c58650` | B | `orphan_bank_credit` | ₹88,025.99 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 105 | `XB-a62845e8316dc78a` | B | `orphan_bank_credit` | ₹83,446.79 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 119 | `XB-a62845e8316dc78a` | B | `orphan_bank_credit` | ₹81,505.90 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 110 | `XB-04b4f96d89d0b243` | B | `orphan_bank_credit` | ₹79,702.74 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 116 | `XB-f2f2c8fbc8390c50` | B | `batched_credit_ambiguous` | ₹77,913.45 | 3 | match | 2 sets of settlements fit: setl_aIe1JZrayg17st; setl_kFq3e1scQjT1GF (no answer within 4 turns) |
| hard | 119 | `XB-bf995a418d4fd795` | B | `orphan_bank_credit` | ₹73,523.73 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 117 | `XA-2bc6bc6024c366e5` | A | `orphan_ledger` | ₹72,466.00 | 1 | orphan_ledger | no rows for order order_WCLA84hQ19SJ4O (no candidate resolution found) |
| hard | 111 | `XB-32f3202aa6ca290c` | B | `batched_credit_ambiguous` | ₹69,535.82 | 3 | match | Bank credit bnk_000048 (6,953,582 paise) matches settlement setl_hPg45ByepBDD77 (6,953,582 paise) exactly. Both amounts are identical, the settlement date 2027-01-12 is within reasonable timing of the credit value_date 2027-01-14, and no other leftover record fits this bank credit. The alternative setl_F3ygxYDCNhXSe1 (also 6,953,582 paise) remains unmatched for now; once this match is accepted, the system will re-evaluate remaining records. |
| hard | 116 | `XB-6cd74a0e646f9e38` | B | `orphan_bank_credit` | ₹69,163.37 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 108 | `XB-4444c3b88cb332b3` | B | `orphan_bank_credit` | ₹67,300.68 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 103 | `XB-778a254e9dc3192c` | B | `batched_credit_ambiguous` | ₹67,218.71 | 4 | match | The bank credit bnk_000018 (6,721,871 paise) matches exactly with the sum of settlements setl_9QwQsA7MTRYiMC (2,264,799 paise) and setl_RqmdOykWYdGnaP (4,457,072 paise). The gate confirms delta is 0. Timing fits: credit date 2026-12-07 falls between settlement dates 2026-12-01 and 2026-12-07. This pairing resolves the ambiguity noted by the matcher, leaving setl_yZdb2U97SgQNOC for bnk_000022. |
| hard | 104 | `XA-098757952387d157` | A | `orphan_payment` | ₹66,939.00 | 1 | orphan_payment | no ledger entry for order order_WkfwnnoA7XL2tw (no candidate resolution found) |
| hard | 103 | `XB-1353730d4dc47be4` | B | `orphan_bank_credit` | ₹65,967.64 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 103 | `XB-5be480cd315abeb5` | B | `batched_credit_ambiguous` | ₹64,985.90 | 2 | match | Bank credit bnk_000097 (6498590 paise, dated 2027-03-26) matches exactly with settlement setl_5CnAbcGiHHThjl (6498590 paise, dated 2027-03-24). The amounts are identical and the timing is consistent (settlement date prior to credit value date). This resolves one of the ambiguous credits leaving the other complex batch for review. |
| hard | 100 | `XB-995282b8419349c4` | B | `orphan_bank_credit` | ₹63,815.18 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 100 | `XB-90e418dec7900daa` | B | `orphan_bank_credit` | ₹62,124.83 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 109 | `XB-77007bd0045fb792` | B | `batched_credit_ambiguous` | ₹59,816.08 | 4 | match | The bank credit bnk_000067 (amount 5981608) matches exactly with the sum of settlements setl_6WDRBkNs0MvoBr (4310229) and setl_xX0bqSxn1QVu5r (1671379). The gate passes with delta 0. Timing fits: credit value_date 2027-02-09 aligns with settlement dates 2027-02-08 and 2027-02-03. This pairing is deterministic and leaves no ambiguity. |
| hard | 115 | `XA-30ce50c7f1c00fba` | A | `orphan_payment` | ₹57,923.00 | 1 | orphan_payment | no ledger entry for order order_35pRSK8oEmiSKb (no candidate resolution found) |
| hard | 115 | `XA-e845ef89f39e4667` | A | `dispute_hold` | ₹57,825.00 | 3 | dispute_hold | 5782500 paise held by an open or lost dispute (no candidate resolution found) |
| hard | 109 | `XB-7178883c61217244` | B | `unsettled` | ₹57,681.41 | 1 | unsettled | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 115 | `XA-17c49de5afe643cc` | A | `orphan_ledger` | ₹57,216.00 | 1 | orphan_ledger | no rows for order order_P0k0D3o5Q7heSg (no candidate resolution found) |
| hard | 110 | `XB-6acb9a7ed5db1370` | B | `orphan_bank_credit` | ₹57,056.97 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 113 | `XB-1324ec14cc5755a8` | B | `unsettled` | ₹55,634.57 | 1 | unsettled | not processed by Razorpay yet (no UTR) (no candidate resolution found) |
| hard | 117 | `XB-c4d560c3e7e8b11e` | B | `unsettled` | ₹55,372.78 | 1 | match | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 118 | `XA-21c7d4058558ad95` | A | `orphan_ledger` | ₹54,672.00 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-000322' (no candidate resolution found) |
| hard | 112 | `XB-c814c3f7486838aa` | B | `orphan_bank_credit` | ₹53,182.00 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 103 | `XB-7437cf2bc87243f6` | B | `orphan_bank_credit` | ₹52,846.68 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 110 | `XB-fea0da625144a7e6` | B | `orphan_bank_credit` | ₹52,275.84 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 105 | `XB-cd64a6d5a02ef837` | B | `orphan_bank_credit` | ₹51,844.63 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 111 | `XA-4268c2db8148bcbd` | A | `orphan_payment` | ₹51,494.00 | 1 | orphan_payment | no ledger entry for order order_0dPUEnrCQ9urgG (no candidate resolution found) |
| hard | 101 | `XB-7437cf2bc87243f6` | B | `orphan_bank_credit` | ₹50,842.36 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 113 | `XA-06ac6f1806fe8e1b` | A | `orphan_ledger` | ₹50,584.00 | 1 | orphan_ledger | no rows for order order_egLrSVdshqNxhg (no candidate resolution found) |
| hard | 107 | `XB-cd64a6d5a02ef837` | B | `orphan_bank_credit` | ₹49,827.43 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 108 | `XA-ed18b952198cde49` | A | `orphan_ledger` | ₹49,813.64 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-000228' (no candidate resolution found) |
| hard | 110 | `XB-47270772f5aed9bd` | B | `orphan_bank_credit` | ₹49,675.16 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 115 | `XB-bef22c7db569166d` | B | `unsettled` | ₹49,417.43 | 1 | unsettled | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 114 | `XA-6dce1f0be6ce65ec` | A | `orphan_payment` | ₹48,396.00 | 1 | orphan_payment | no ledger entry for order order_dRkw2plHDegApt (no candidate resolution found) |
| hard | 113 | `XB-6ce26285daf18688` | B | `orphan_bank_credit` | ₹48,256.03 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 118 | `XB-4949b8109fe3156c` | B | `orphan_bank_credit` | ₹48,057.13 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 103 | `XB-0154d3e094134f91` | B | `unsettled` | ₹47,231.64 | 1 | unsettled | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 115 | `XB-0b076b544d1e6c9a` | B | `orphan_bank_credit` | ₹46,965.67 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 101 | `XA-659a91effb8d0ae1` | A | `orphan_payment` | ₹46,825.00 | 1 | orphan_payment | no ledger entry for order order_WZMWTWCc1o3dPY (no candidate resolution found) |
| hard | 109 | `XA-2c98e508174046ab` | A | `orphan_ledger` | ₹46,781.00 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-000152' (no candidate resolution found) |
| hard | 111 | `XA-142801dfb5e09d27` | A | `partial_payment` | ₹46,224.60 | 2 | partial_payment | paid 3081640 of 7704100 paise (no candidate resolution found) |
| hard | 106 | `XA-f0fa9e5a9021554c` | A | `dispute_hold` | ₹45,535.00 | 3 | dispute_hold | 4553500 paise held by an open or lost dispute (no candidate resolution found) |
| hard | 108 | `XA-70870be59e3a8394` | A | `orphan_payment` | ₹45,442.00 | 1 | orphan_payment | no ledger entry for order order_808EUikbz57J8l (no candidate resolution found) |
| hard | 100 | `XB-5ed033ac554d31e5` | B | `orphan_bank_credit` | ₹45,217.89 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 119 | `XA-d2660cb89b6de838` | A | `orphan_payment` | ₹45,068.00 | 1 | orphan_payment | no ledger entry for order order_9K82lBH6EpbF1e (no candidate resolution found) |
| hard | 105 | `XA-23a5e3346724d549` | A | `orphan_ledger` | ₹44,892.00 | 1 | orphan_ledger | no rows for order order_QNqeHJfEXHyBBp (no candidate resolution found) |
| hard | 116 | `XB-c4a639abc7f387d3` | B | `orphan_bank_credit` | ₹43,418.56 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 114 | `XA-1879379bdb742d13` | A | `orphan_payment` | ₹42,551.00 | 1 | orphan_payment | no ledger entry for order order_Qe3XrtSsFBOQK4 (no candidate resolution found) |
| hard | 119 | `XA-7b1f793fa05bd0a8` | A | `orphan_ledger` | ₹41,870.00 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-001848' (no candidate resolution found) |
| hard | 114 | `XA-cc57377af57bbbd9` | A | `orphan_payment` | ₹41,703.20 | 1 | orphan_payment | no ledger entry for order order_Udqtdvw60Gbps9 (no candidate resolution found) |
| hard | 113 | `XB-e57ba466c937d933` | B | `orphan_bank_credit` | ₹41,362.21 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 106 | `XA-f560cef4fcf0d319` | A | `orphan_ledger` | ₹41,244.00 | 1 | orphan_ledger | no rows for order order_B35pRJrlyRnEds (no candidate resolution found) |
| hard | 119 | `XB-dfe789f5f67c4fbf` | B | `unsettled` | ₹40,161.79 | 1 | unsettled | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 104 | `XB-5e42469f598d8434` | B | `unsettled` | ₹37,433.90 | 1 | unsettled | not processed by Razorpay yet (no UTR) (no candidate resolution found) |
| hard | 109 | `XA-77b3d3c9cfa3b8cf` | A | `partial_payment` | ₹37,309.80 | 2 | partial_payment | paid 2487320 of 6218300 paise (no candidate resolution found) |
| hard | 102 | `XA-1652e3393eb06d58` | A | `orphan_ledger` | ₹36,907.00 | 1 | orphan_ledger | no rows for order order_uOmvVfbwMJBWZ2 (no candidate resolution found) |
| hard | 111 | `XA-ec3428c239ce1c46` | A | `orphan_ledger` | ₹36,797.00 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-001564' (no candidate resolution found) |
| hard | 104 | `XA-9bc51e192772b5cb` | A | `orphan_ledger` | ₹36,670.58 | 1 | orphan_ledger | no rows for order order_Rk6L3tfyskVh0i (no candidate resolution found) |
| hard | 107 | `XA-e74ed30765236387` | A | `orphan_ledger` | ₹35,686.00 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-001901' (no candidate resolution found) |
| hard | 113 | `XA-0802a82cbe83747a` | A | `dispute_hold` | ₹35,284.00 | 3 | dispute_hold | 3528400 paise held by an open or lost dispute (no candidate resolution found) |
| hard | 111 | `XB-99ff38dac29c1e8c` | B | `unsettled` | ₹35,046.11 | 1 | match | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 113 | `XA-3641a1ded442bb7d` | A | `orphan_ledger` | ₹34,202.00 | 1 | orphan_ledger | no rows for order order_BCxZAlTAKa23ul (no candidate resolution found) |
| hard | 113 | `XA-e39b84383f305d7a` | A | `orphan_ledger` | ₹34,112.99 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-000006' (no candidate resolution found) |
| hard | 109 | `XA-4426755ba75fba7a` | A | `orphan_payment` | ₹33,929.00 | 1 | orphan_payment | no ledger entry for order order_wCZm9xV0Hyn1Kd (no candidate resolution found) |
| hard | 108 | `XA-163b79be86510563` | A | `orphan_payment` | ₹33,100.00 | 1 | orphan_payment | no ledger entry for order order_qx4fRPYkc4oi56 (no candidate resolution found) |
| hard | 114 | `XA-fd4cf3050d0962c4` | A | `orphan_ledger` | ₹32,667.00 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-001056' (no candidate resolution found) |
| hard | 115 | `XA-13050f637494cc54` | A | `orphan_payment` | ₹32,364.00 | 1 | orphan_payment | no ledger entry for order order_b4LhwwpWxLCtDH (no candidate resolution found) |
| hard | 101 | `XB-b670f88ae6ae3d0d` | B | `unsettled` | ₹32,231.84 | 1 | unsettled | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 106 | `XA-82a64fa9be04d1a9` | A | `orphan_payment` | ₹31,929.00 | 1 | orphan_payment | no ledger entry for order order_lCGdOL7cTYW3Vf (no candidate resolution found) |
| hard | 118 | `XB-90e418dec7900daa` | B | `orphan_bank_credit` | ₹31,526.26 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 108 | `XB-34a61433838d2cdb` | B | `unsettled` | ₹29,657.33 | 1 | match | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 100 | `XA-c9638a8521024440` | A | `partial_payment` | ₹29,331.20 | 2 | partial_payment | paid 11732480 of 14665600 paise (no candidate resolution found) |
| hard | 116 | `XA-5290d329a2b3d418` | A | `orphan_payment` | ₹29,100.00 | 1 | orphan_payment | no ledger entry for order order_eV3vuQjXhVUwTe (no candidate resolution found) |
| hard | 116 | `XA-65904833fa49a56e` | A | `orphan_payment` | ₹28,706.00 | 1 | orphan_payment | no ledger entry for order order_3Gvtj5AIGIWvSp (no candidate resolution found) |
| hard | 119 | `XA-0d9d7ae85bbfcfbc` | A | `orphan_payment` | ₹28,515.93 | 1 | orphan_payment | no ledger entry for order order_573Fw711DmB22B (no candidate resolution found) |
| hard | 107 | `XB-d8cf56655f9e21ca` | B | `unsettled` | ₹28,403.62 | 1 | unsettled | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 113 | `XB-a9973c19e98a2fe1` | B | `orphan_bank_credit` | ₹28,290.26 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 113 | `XB-6c8e596a324c236d` | B | `batched_credit_ambiguous` | ₹27,825.59 | 4 | match | 2 sets of settlements fit: setl_7pVsdZETbK4xFq+setl_9DnHgiq0Iytv19; setl_9DnHgiq0Iytv19+setl_qv8qc65anCWnFG (no answer within 4 turns) |
| hard | 109 | `XB-4320b55ded29908e` | B | `orphan_bank_credit` | ₹27,751.47 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 104 | `XB-a8acc67cb9964b40` | B | `orphan_bank_credit` | ₹27,612.88 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 112 | `XB-facdb3d081301b8f` | B | `unsettled` | ₹27,069.12 | 1 | unsettled | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 108 | `XA-ed3e3885e6d169ad` | A | `orphan_ledger` | ₹26,955.00 | 1 | orphan_ledger | no rows for order order_Xx01gyZKEHVlit (no candidate resolution found) |
| hard | 115 | `XB-363748f1637c3642` | B | `orphan_bank_credit` | ₹26,042.81 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 117 | `XB-0b076b544d1e6c9a` | B | `orphan_bank_credit` | ₹25,373.02 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 118 | `XB-5dfe6649572350c4` | B | `unsettled` | ₹25,302.02 | 1 | unsettled | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 118 | `XB-c139d12082929ca8` | B | `unsettled` | ₹25,302.02 | 1 | unsettled | processed, but no bank credit on the statement for it (no candidate resolution found) |
| hard | 117 | `XB-f17ede2333d83e5d` | B | `unsettled` | ₹24,547.73 | 1 | unsettled | not processed by Razorpay yet (no UTR) (no candidate resolution found) |
| hard | 102 | `XB-b91fffa1750cc62e` | B | `orphan_bank_credit` | ₹22,833.79 | 1 | orphan_bank_credit | credit from another payer; no Razorpay settlement fits (no candidate resolution found) |
| hard | 109 | `XA-96969d05b8fc205b` | A | `orphan_ledger` | ₹22,765.07 | 1 | orphan_ledger | no Razorpay order matches receipt 'INV-000156' (no candidate resolution found) |
| hard | 114 | `XB-b455d142d100dacc` | B | `unsettled` | ₹22,527.28 | 1 | unsettled | processed, but no bank credit on the statement for it (no candidate resolution found) |

## Failures

Every accepted match that isn't exactly a ground-truth group (2). *Should be* gives, for each member in order, the true group it belongs to.

| Preset | Seed | Match | Rule | Members | Should be |
|---|---|---|---|---|---|
| hard | 114 | `MA-bd0456037670c183` | agent `agent_residue_pair` | ledger:L-000815, razorpay_txn:pay_PK7TXHRp5G4y1c | dispute_hold:X-000103, orphan_payment:X-000101 |
| hard | 115 | `MA-8ab1033d67a39d24` | S2 `receipt_edit1` | ledger:L-000001, razorpay_txn:pay_nCpOrWXzRdHbjP | orphan_ledger:X-000001, orphan_payment:X-000003 |

Unsafe accepts (10): ambiguous credits the matcher accepted anyway.

| Preset | Seed | Match | Credit | Pick was right |
|---|---|---|---|---|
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

Gate rejects across all runs: 3.
