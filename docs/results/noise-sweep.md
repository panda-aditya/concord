# Noise sweep

One noise knob at a time, from 0% to 100% of its `adversarial` value; every other setting at `realistic`. Each point pools seeds 100–104 (5 datasets of 2,000 orders). Deterministic stages only. The ceiling is the share of records that truly belong to a match, so a knob that creates real exceptions lowers it along with the match rate.

- Generated: 2026-12-18 05:01 UTC
- Versions: code 0.1.0, matcher 1, generator 5
- Machine: cpu: AMD Ryzen 9 8945HS w/ Radeon 780M Graphics, logical_cpus: 16, memory: 15 GB, os: Windows-11, python: 3.12.13

| Knob | Level | Value | Match rate | Ceiling | Precision | Worst-seed precision | Wrong | Unsafe |
|---|---|---|---|---|---|---|---|---|
| `batching_rate` | 0% | 0.0 | 96.28% | 96.41% | 100.00% | 100.00% | 0 | 0 |
| `batching_rate` | 25% | 0.125 | 96.28% | 96.41% | 100.00% | 100.00% | 0 | 1 |
| `batching_rate` | 50% | 0.25 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `batching_rate` | 75% | 0.375 | 96.21% | 96.38% | 100.00% | 100.00% | 0 | 2 |
| `batching_rate` | 100% | 0.5 | 96.18% | 96.35% | 100.00% | 100.00% | 0 | 2 |
| `utr_missing_rate` | 0% | 0.0 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `utr_missing_rate` | 25% | 0.0875 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `utr_missing_rate` | 50% | 0.175 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `utr_missing_rate` | 75% | 0.2625 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `utr_missing_rate` | 100% | 0.35 | 96.25% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `utr_garble_rate` | 0% | 0.0 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 0 |
| `utr_garble_rate` | 25% | 0.05 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `utr_garble_rate` | 50% | 0.1 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 3 |
| `utr_garble_rate` | 75% | 0.15 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 3 |
| `utr_garble_rate` | 100% | 0.2 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 3 |
| `narration_noise` | 0% | 0.0 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `narration_noise` | 25% | 0.225 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `narration_noise` | 50% | 0.45 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `narration_noise` | 75% | 0.675 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `narration_noise` | 100% | 0.9 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `date_lag_days` | 0% | 0 | 96.29% | 96.43% | 100.00% | 100.00% | 0 | 1 |
| `date_lag_days` | 25% | 0 | 96.29% | 96.43% | 100.00% | 100.00% | 0 | 1 |
| `date_lag_days` | 50% | 1 | 96.29% | 96.42% | 100.00% | 100.00% | 0 | 1 |
| `date_lag_days` | 75% | 2 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `date_lag_days` | 100% | 3 | 96.26% | 96.39% | 100.00% | 100.00% | 0 | 1 |
| `receipt_mismatch_rate` | 0% | 0.0 | 96.40% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `receipt_mismatch_rate` | 25% | 0.075 | 96.22% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `receipt_mismatch_rate` | 50% | 0.15 | 96.06% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `receipt_mismatch_rate` | 75% | 0.225 | 95.96% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `receipt_mismatch_rate` | 100% | 0.3 | 95.77% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `partial_refund_rate` | 0% | 0.0 | 96.17% | 96.32% | 100.00% | 100.00% | 0 | 1 |
| `partial_refund_rate` | 25% | 0.03 | 96.26% | 96.39% | 100.00% | 100.00% | 0 | 1 |
| `partial_refund_rate` | 50% | 0.06 | 96.31% | 96.45% | 100.00% | 100.00% | 0 | 1 |
| `partial_refund_rate` | 75% | 0.09 | 96.41% | 96.53% | 100.00% | 100.00% | 0 | 0 |
| `partial_refund_rate` | 100% | 0.12 | 96.47% | 96.59% | 100.00% | 100.00% | 0 | 0 |
| `full_refund_rate` | 0% | 0.0 | 96.25% | 96.37% | 100.00% | 100.00% | 0 | 1 |
| `full_refund_rate` | 25% | 0.01 | 96.27% | 96.39% | 100.00% | 100.00% | 0 | 1 |
| `full_refund_rate` | 50% | 0.02 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `full_refund_rate` | 75% | 0.03 | 96.28% | 96.42% | 100.00% | 100.00% | 0 | 1 |
| `full_refund_rate` | 100% | 0.04 | 96.31% | 96.44% | 100.00% | 100.00% | 0 | 1 |
| `dispute_rate` | 0% | 0.0 | 96.77% | 96.90% | 100.00% | 100.00% | 0 | 1 |
| `dispute_rate` | 25% | 0.0125 | 96.17% | 96.30% | 100.00% | 100.00% | 0 | 1 |
| `dispute_rate` | 50% | 0.025 | 95.41% | 95.56% | 100.00% | 100.00% | 0 | 1 |
| `dispute_rate` | 75% | 0.0375 | 94.91% | 95.05% | 100.00% | 100.00% | 0 | 1 |
| `dispute_rate` | 100% | 0.05 | 94.53% | 94.67% | 100.00% | 100.00% | 0 | 1 |
| `adjustment_rate` | 0% | 0.0 | 96.35% | 96.48% | 100.00% | 100.00% | 0 | 1 |
| `adjustment_rate` | 25% | 0.075 | 96.22% | 96.35% | 100.00% | 100.00% | 0 | 1 |
| `adjustment_rate` | 50% | 0.15 | 96.06% | 96.19% | 100.00% | 100.00% | 0 | 1 |
| `adjustment_rate` | 75% | 0.225 | 95.87% | 96.00% | 100.00% | 100.00% | 0 | 1 |
| `adjustment_rate` | 100% | 0.3 | 95.65% | 95.78% | 100.00% | 100.00% | 0 | 1 |
| `unexplained_delta_rate` | 0% | 0.0 | 96.37% | 96.50% | 100.00% | 100.00% | 0 | 1 |
| `unexplained_delta_rate` | 25% | 0.025 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `unexplained_delta_rate` | 50% | 0.05 | 96.10% | 96.23% | 100.00% | 100.00% | 0 | 1 |
| `unexplained_delta_rate` | 75% | 0.075 | 96.04% | 96.17% | 100.00% | 100.00% | 0 | 1 |
| `unexplained_delta_rate` | 100% | 0.1 | 96.01% | 96.14% | 100.00% | 100.00% | 0 | 1 |
| `orphan_rate` | 0% | 0.0 | 98.17% | 98.30% | 100.00% | 100.00% | 0 | 1 |
| `orphan_rate` | 25% | 0.025 | 95.83% | 95.97% | 100.00% | 100.00% | 0 | 1 |
| `orphan_rate` | 50% | 0.05 | 93.51% | 93.66% | 100.00% | 100.00% | 0 | 1 |
| `orphan_rate` | 75% | 0.075 | 91.00% | 91.19% | 100.00% | 100.00% | 0 | 1 |
| `orphan_rate` | 100% | 0.1 | 88.51% | 88.71% | 100.00% | 100.00% | 0 | 1 |
| `duplicate_rate` | 0% | 0.0 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `duplicate_rate` | 25% | 0.0125 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `duplicate_rate` | 50% | 0.025 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `duplicate_rate` | 75% | 0.0375 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `duplicate_rate` | 100% | 0.05 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `tie_rate` | 0% | 0.0 | 96.26% | 96.40% | 100.00% | 100.00% | 0 | 0 |
| `tie_rate` | 25% | 0.0375 | 96.27% | 96.40% | 100.00% | 100.00% | 0 | 1 |
| `tie_rate` | 50% | 0.075 | 96.28% | 96.41% | 100.00% | 100.00% | 0 | 1 |
| `tie_rate` | 75% | 0.1125 | 96.28% | 96.42% | 100.00% | 100.00% | 0 | 1 |
| `tie_rate` | 100% | 0.15 | 96.29% | 96.42% | 100.00% | 100.00% | 0 | 1 |

## Change in match rate, 0% to 100% of the `adversarial` value

- `orphan_rate` from 0.0 to 0.1: match rate 98.17% → 88.51% (-9.66 pp), ceiling 98.30% → 88.71%
- `dispute_rate` from 0.0 to 0.05: match rate 96.77% → 94.53% (-2.24 pp), ceiling 96.90% → 94.67%
- `adjustment_rate` from 0.0 to 0.3: match rate 96.35% → 95.65% (-0.70 pp), ceiling 96.48% → 95.78%
- `receipt_mismatch_rate` from 0.0 to 0.3: match rate 96.40% → 95.77% (-0.63 pp), ceiling 96.40% → 96.40%
- `unexplained_delta_rate` from 0.0 to 0.1: match rate 96.37% → 96.01% (-0.36 pp), ceiling 96.50% → 96.14%
- `batching_rate` from 0.0 to 0.5: match rate 96.28% → 96.18% (-0.10 pp), ceiling 96.41% → 96.35%
- `date_lag_days` from 0 to 3: match rate 96.29% → 96.26% (-0.03 pp), ceiling 96.43% → 96.39%
- `utr_missing_rate` from 0.0 to 0.35: match rate 96.27% → 96.25% (-0.02 pp), ceiling 96.40% → 96.40%
- `duplicate_rate` from 0.0 to 0.05: match rate 96.27% → 96.27% (+0.00 pp), ceiling 96.40% → 96.40%
- `narration_noise` from 0.0 to 0.9: match rate 96.27% → 96.27% (+0.00 pp), ceiling 96.40% → 96.40%
- `utr_garble_rate` from 0.0 to 0.2: match rate 96.27% → 96.27% (+0.00 pp), ceiling 96.40% → 96.40%
- `tie_rate` from 0.0 to 0.15: match rate 96.26% → 96.29% (+0.03 pp), ceiling 96.40% → 96.42%
- `full_refund_rate` from 0.0 to 0.04: match rate 96.25% → 96.31% (+0.06 pp), ceiling 96.37% → 96.44%
- `partial_refund_rate` from 0.0 to 0.12: match rate 96.17% → 96.47% (+0.30 pp), ceiling 96.32% → 96.59%
