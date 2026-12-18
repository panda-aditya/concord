# Razorpay test-mode smoke run `2612180442`: PASS (SIMULATED settlement)

> **SIMULATED settlement.** Razorpay hadn't settled this run when the report was built, so the settlement below is made up: its id, UTR and settlement time (T+2 working days at 10:00 IST (assumed)). Everything else comes from Razorpay test mode, read-only: the orders, each payment's amount, fee, GST and method, and each refund. The bank statement is synthesised, as in every run. Each row's credit and debit are computed from its amount and fee, so the net checks under Domain checks hold by construction here; the fee and GST check uses Razorpay's own figures. This report is replaced by the real one once the settlement lands (`concord razorpay pull`, then `build`).

Key `rzp_test_…UPk1` (test mode), 6 orders planned, seed 0. Bank statement synthesised from the settlements with the `realistic` bank noise, since the test-mode payout is stubbed.

Passes when at least one (simulated) settlement is matched to its bank credit exactly as ground truth has it, with no wrong match. Settlements reconciled: `setl_SIMC5D134DD8`.

## Orders

| Receipt | Order | Amount | Plan | Payments | Refunds |
|---|---|---|---|---|---|
| INV-2612180442001 | `order_UDNj7H1xbb141A` | ₹1,930.50 | pay | `pay_UDNoTS7uuLpndq` created, `pay_UDNqyMsHGWJ0YN` captured | none |
| INV-2612180442002 | `order_UDNj7RHaztFY0r` | ₹999.00 | full_refund | `pay_UDNrNpKjKVEHY9` captured | `rfnd_UDNt6foc6T1Ol2` ₹999.00 |
| INV-2612180442003 | `order_UDNj7Ztd0S0HqN` | ₹1,499.00 | partial_refund | `pay_UDNrmwBiwQJ6cL` captured | `rfnd_UDNt95Jd5UUrcK` ₹499.00 |
| INV-2612180442004 | `order_UDNj7jI50qyRUN` | ₹2,829.50 | pay | `pay_UDNsFGF738jp23` captured | none |
| INV-2612180442005 | `order_UDNj7rOyilhrM8` | ₹799.00 | pay | `pay_UDNshAiSbDA4kY` captured | none |
| INV-2612180442006 | `order_UDNj7yWaIbloLc` | ₹499.00 | leave_unpaid | none | none |

## Settlements

| Settlement | UTR | Rows | Σ credit - Σ debit | Fees (GST) | Settled | Fetch API |
|---|---|---|---|---|---|---|
| `setl_SIMC5D134DD8` | `SIM8947526707017` | 7 | ₹6,368.86 | ₹190.14 (₹29.00) | 2026-12-22 10:00 IST | simulated; nothing to fetch |

## Domain checks

- Payments with `credit = amount - fee` and no debit: 5 of 5.
- Payments whose fee and tax fit ADR-004's formula (base fee rounded half up, then 18% GST on it) at some whole-bps rate: 3 of 5.
  - `pay_UDNqyMsHGWJ0YN`: amount ₹1,930.50, fee ₹45.55, tax ₹6.94; doesn't fit the formula.
  - `pay_UDNrNpKjKVEHY9`: amount ₹999.00, fee ₹23.58, tax ₹3.60; fits at 200 bps.
  - `pay_UDNrmwBiwQJ6cL`: amount ₹1,499.00, fee ₹35.38, tax ₹5.40; fits at 200 bps.
  - `pay_UDNsFGF738jp23`: amount ₹2,829.50, fee ₹66.77, tax ₹10.18; doesn't fit the formula.
  - `pay_UDNshAiSbDA4kY`: amount ₹799.00, fee ₹18.86, tax ₹2.88; fits at 200 bps.
- Refunds with `debit = amount` and no credit: 2 of 2.
- Settlements with a UTR: 1 of 1.

## Pipeline

Run `run_029af66e7c25295a`.

| Loop | Records | True matches | Accepted | Correct | Exceptions | Match rate |
|---|---|---|---|---|---|---|
| A | 13 | 5 | 5 | 5 | 1 | 92.30% |
| B | 2 | 1 | 1 | 1 | 0 | 100.00% |

Precision 100.00%, match rate 93.33% (ceiling 93.33%).


### Exceptions

| Loop | Category | At risk | Diagnosis |
|---|---|---|---|
| A | orphan_ledger | ₹499.00 | no rows for order order_UDNj7yWaIbloLc |
