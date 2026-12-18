# Domain primer

What Concord reconciles, the Razorpay facts it depends on, and the identities the matcher enforces. Anything marked **(to verify)** must be confirmed against real test-mode data in Phase 7 before we rely on it in a claim. The smoke run's report (`concord razorpay build`, ADR-024) checks the fee and tax formula, the net identities and, where the settlement fetch answers, the settlement invariant.

## Money flow

```
Customer pays  →  Payment (pay_…) captured against Order (order_…, receipt = merchant's ID)
               →  Razorpay deducts fee, which includes 18% GST on the fee
               →  Captured payments, minus refunds, adjustments and dispute holds, roll into a Settlement (setl_…)
               →  Settlement is paid out to the merchant's bank with a UTR
               →  Bank statement shows one credit line (amount, date, narration, maybe UTR)
```

Three sources describe this flow and never line up cleanly:

| Source | Grain | Key fields | Typical problems |
|---|---|---|---|
| Internal ledger | order or invoice | `receipt`, `amount_due` | receipt typos, prefixes, leading zeros; split or partial payment; orders never paid |
| Razorpay recon | one row per payment, refund, transfer or adjustment | `entity_id`, `order_id`, `order_receipt`, `settlement_id`, `settlement_utr` | missing `settlement_utr` before processing; refunds after settlement; disputes; duplicates in exports |
| Bank statement | one line per credit | value date, amount, narration | batching of several settlements, missing or garbled UTR, date lag, unexplained deductions |

Concord reconciles two loops:

- **Loop A (transaction level):** ledger entry ↔ recon row(s).
- **Loop B (cash level):** settlement(s) ↔ bank credit(s).

Together they trace every rupee from order to bank.

## Razorpay Settlement Recon API

`GET /v1/settlements/recon/combined` with HTTP Basic auth (key id, key secret).

| Param | Required | Notes |
|---|---|---|
| `year` | yes | 4 digits |
| `month` | yes | 1–12 |
| `day` | no | 1–31; behaviour when omitted not documented **(to verify)** |
| `count` | no | 1–1000 |
| `skip` | no | offset; docs don't say whether it counts items or settlements **(to verify)** |

Response: `{"entity": "collection", "count": n, "items": [...]}`. Each item is one settled transaction:

| Field | Type | Meaning | Concord model field |
|---|---|---|---|
| `entity_id` | str | `pay_…`, `rfnd_…`, `trf_…`, `adj_…` | `entity_id` |
| `type` | str | `payment`, `refund`, `transfer`, `adjustment` | `type` |
| `debit` | int paise | amount taken from the merchant | `debit` |
| `credit` | int paise | amount given to the merchant | `credit` |
| `amount` | int paise | gross transaction amount | `amount` |
| `currency` | str | ISO code; Concord accepts `INR` only | checked, not stored |
| `fee` | int paise | Razorpay fee **including** GST | `fee` |
| `tax` | int paise | GST part of `fee` | `tax` |
| `on_hold` | bool | settlement held (transfers) | `on_hold` |
| `settled` | bool | whether settled | `settled` |
| `created_at` | int (unix s) | transaction time | `created_at` (UTC) |
| `settled_at` | int (unix s) | settlement time | `settled_at` (UTC) |
| `settlement_id` | str | `setl_…` | `settlement_id` |
| `settlement_utr` | str \| null | bank UTR of the settlement; null before it's processed | `settlement_utr` |
| `payment_id` | str \| null | parent payment for refunds and transfers | `payment_id` |
| `order_id` | str \| null | `order_…` | `order_id` |
| `order_receipt` | str \| null | merchant's receipt on the order | `order_receipt` |
| `dispute_id` | str \| null | dispute on the transaction | `dispute_id` |
| `credit_type` | str | undocumented; sample value `default` | `credit_type` |
| `posted_at` | int \| null | undocumented | kept in `raw` |
| `description`, `notes` | str \| object \| null | free text; `notes` is documented as an object but the sample shows a string | kept in `raw` |
| `method`, `card_network`, `card_issuer`, `card_type` | str \| null | payment instrument | `method`; the rest kept in `raw` |

Facts from the docs and samples:

- Amounts are integers in currency subunits, so **paise** for INR. Timestamps are 10-digit unix **seconds**.
- Nullability isn't documented. The adapter treats every field outside `entity_id`, `type`, `debit`, `credit`, `amount`, `fee`, `tax`, `created_at` and `settlement_id` as nullable.
- `card_network` values in the samples don't match the documented enum (`MC` vs `MasterCard`), so it stays a free string.
- **Payment sample:** `amount 100000`, `fee 2900`, `tax 0`, `credit 97100`, `debit 0`. So for a payment, `credit = amount − fee`.
- **Refund sample:** `amount 242500`, `debit 242500`, `credit 0`, `fee 0`. So for a refund, `debit = amount`.
- **Transfer sample:** `fee 296`, `tax 46`, consistent with `fee` including `tax` (base fee 250).

### Settlement entity

`{id, entity: "settlement", amount, status, fees, tax, utr, created_at}`. `status` is `created`, `processed` or `failed`. `amount` is what's paid to the bank. The docs don't say whether `fees` and `tax` are informational totals or netted separately **(to verify)**.

The settlement fetch endpoints are "coming soon" in test mode, so Concord **derives** `Settlement` objects by grouping recon rows on `settlement_id`. In test mode, settlements are created automatically from the test balance, reach `processed` in about two minutes, and carry a mock UTR. The bank payout itself is stubbed.

There is no API to create a settlement.

## Fee and GST model

Concord's convention, used by the synthetic generator and the S2 fee check:

```
base_fee = round_half_up(amount × fee_rate_bps / 10_000)
tax      = round_half_up(base_fee × 18 / 100)
fee      = base_fee + tax
credit   = amount − fee          (payments)
```

All arithmetic is integer. `fee_rate_bps` is a per-method config value (basis points), never hardcoded. The real rounding mode isn't documented; the S2 check therefore allows ±1 paise on `tax` and flags anything wider as a fee anomaly **(to verify)**.

**First real data (test mode, five wallet payments, run `2612180442`, ADR-024).** `fee − tax` was exactly 2.00% of the amount on all five, so `fee` includes GST. `tax` matched `round_half_up(base_fee × 18 / 100)` on three (₹999, ₹1,499, ₹799) and was one paisa lower on the two amounts with paise: ₹1,930.50 (base 3,861, tax 694 where the formula gives 695) and ₹2,829.50 (base 5,659, tax 1,018 where it gives 1,019). So the rounding isn't plain half-up on the base fee; five rows don't settle what it is. Both differences are within the S2 check's ±1 paise.

## Identities

1. **Row net effect.** `net(row) = credit − debit`. Positive for payments, negative for refunds, either sign for adjustments.
2. **Settlement invariant.** `settlement.amount == Σ net(row)` over the settlement's rows. This holds whether fees are netted into `credit` (as in the samples) or listed separately, as long as `credit` and `debit` are the settled amounts **(to verify on real data; Phase 7)**.
3. **Payment identity.** For a payment row, `credit == amount − fee` and `0 ≤ tax ≤ fee`.
4. **Refund identity.** For a refund row, `debit == amount` and `credit == 0`.
5. **Order identity (Loop A).** For a fully reconciled ledger entry: `amount_due == Σ amount(payments on the order) − Σ amount(refunds on those payments)` adjusted for any partial-payment state recorded in the ledger. Fees are not part of the ledger amount.
6. **Cash identity (Loop B).** For a bank credit `b` matched to settlements `S`: `b.amount == Σ s.amount for s in S`. Several settlements can arrive as one credit, so finding `S` is a bounded subset-sum problem.
7. **Conservation.** Over a run, `Σ inputs == Σ matched + Σ exceptions` for each source, in paise.

A delta that breaks an identity is either explained by linked records or a proposed journal entry with a category, or the match is rejected.

## Exception categories

| Category | Loop | Meaning |
|---|---|---|
| `orphan_ledger` | A | ledger entry with no payment |
| `orphan_payment` | A | payment whose order matches no ledger entry, or a refund whose payment isn't in the export |
| `partial_payment` | A | payments cover only part of `amount_due` |
| `partial_refund` | A | refund smaller than the payment, after or before settlement |
| `overpayment` | A | payments exceed the amount due, with no refund involved |
| `dispute_hold` | A | funds held by a dispute; later won (released) or lost (debited) |
| `adjustment` | A/B | Razorpay adjustment row with no ledger counterpart |
| `duplicate` | any | the same record twice in an export; dedupe, never double-match |
| `fee_anomaly` | A | `fee` or `tax` outside the configured rate tolerance |
| `missing_utr` | B | bank narration has no UTR |
| `garbled_utr` | B | UTR present but corrupted (transposed or missing character) |
| `batched_credit_ambiguous` | B | more than one subset of settlements sums to the credit |
| `unexplained_deduction` | B | bank credit is short of the settlement total with no record explaining it |
| `orphan_bank_credit` | B | bank credit that matches no settlement |
| `unsettled` | B | settlement with no bank credit yet: not processed (`settlement_utr` null), credit still in transit, or rows netting to zero or less |
| `ambiguous_match` | A | more than one counterpart fits equally well, or two ledger entries name the same order; the matcher abstains rather than guess |

## Bank statement conventions

- Indian bank narrations for settlement credits usually carry a rail prefix (`NEFT`, `IMPS`, `RTGS`) and the UTR, for example `NEFT-UTIBR52026121512345678-RAZORPAY SOFTWARE PVT LTD`. Formats vary by bank, are truncated, and change case.
- Razorpay settlement UTRs in samples look like `1568176960vxp0rj` (digits plus lowercase). Bank-side references can differ in format from Razorpay's; the narration parser extracts candidate tokens and S1/S2 compare them after normalisation.
- The value date can lag the settlement date by 0–3 days, more across bank holidays.

## Input formats (Phase 1)

| Source | Adapter | Format |
|---|---|---|
| Ledger | `concord.ingest.ledger` | CSV `id, receipt, customer_ref, amount_due, created_at, status` plus extra columns kept in `meta`; or a JSON array with the same fields. `amount_due` in rupees (`1499.00`), parsed exactly. `created_at` ISO 8601; no offset means IST. |
| Razorpay recon | `concord.ingest.razorpay_recon` | The API's JSON envelope or a bare item list. Amounts integer paise; timestamps unix seconds. Non-INR rows, float or string amounts and `tax > fee` are rejected with an issue. Unmodelled fields are kept in `raw` and written back unchanged. |
| Bank statement | `concord.ingest.bank` | CSV `txn_date, value_date, narration, ref_no, debit, credit, balance` (configurable), dates `DD/MM/YYYY`, rupee amounts with optional Indian grouping. Only credit lines are kept; ids are `bnk_<line>` by position. |

Every adapter returns an `IngestResult`: the records, the duplicates it dropped (identical, or same id with different contents, which is also an issue) with the positions of both rows, human-readable issues for rows it rejected, and a count of rows skipped on purpose (bank debits). A malformed row becomes an issue and never aborts the rest of the file. Nothing is dropped silently.

### Status of the settlement invariant

Phase 1 confirms the invariant against the documented samples (payment `credit = amount − fee`, refund `debit = amount`) and the hand-built fixture in `tests/fixtures/phase1/`. Confirming it against real test-mode data needs API keys and moves to Phase 7 (ADR-011).
