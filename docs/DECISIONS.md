# Decisions

Architecture decision records. Each entry: context → decision → alternatives → consequences. Append-only once merged; a reversal is a new entry that supersedes an old one.

---

## ADR-001: Stack

**Context.** Concord needs exact integer money arithmetic, typed models, a small reproducible store, a local LLM option that costs nothing, an API and a dashboard. It must be easy to run from a clean clone for judges.

**Decision.**
- Python 3.12 with `uv` (one lockfile, fast installs, pinned interpreter).
- Pydantic v2 for canonical models and for validating LLM output.
- SQLite behind a repository interface for the results store and audit log.
- Pure-Python matcher; subset-sum behind an interface.
- LLM provider interface: Ollama by default (local, free), Anthropic/OpenAI optional via env var. All responses cached by prompt hash.
- FastAPI for the API; Next.js (App Router) + TypeScript + Tailwind for the dashboard.
- pytest + Hypothesis + golden files; ruff; pyright (strict on the `concord` package); GitHub Actions.

**Alternatives.** Postgres from day one (heavier to demo; kept as a swap). Polars-first data handling (not needed until profiling says so). A compiled matcher from the start (premature). Streamlit for the dashboard (faster to build, weaker as the video's main visual).

**Consequences.** One-command setup (`uv sync`, `npm ci`). Two toolchains in CI. Performance work, if needed, goes behind the existing interfaces.

---

## ADR-002: Flat package layout and strict typing scope

**Context.** The plan's layout puts the package at `concord/concord/` and asks for strict type checking on "core".

**Decision.** Keep the package at the repo root (`concord/`, not `src/concord/`), built with hatchling. Pyright runs in strict mode on the whole `concord` package and in standard mode on `tests/` and `scripts/`.

**Alternatives.** `src/` layout (guards against importing the uncommitted tree, but the plan's layout is already fixed and `uv` installs the package in editable mode anyway). Strict on a subset only (no clear "core" boundary; every package touches money).

**Consequences.** Some boilerplate type annotations in tests are optional; library code must be fully typed.

---

## ADR-003: Python 3.12 pinned

**Context.** The plan says Python 3.12; the dev machine has 3.13 as its default.

**Decision.** Pin 3.12 via `.python-version` and `requires-python = ">=3.12,<3.13"`. `uv` fetches 3.12 automatically.

**Alternatives.** Allow 3.12+ (risk of behaviour drift between dev and CI).

**Consequences.** Moving to 3.13 later is a one-line change plus a CI run.

---

## ADR-004: Fee includes GST; integer rounding half-up

**Context.** Razorpay's recon rows carry `fee` and `tax`. The samples show `credit = amount − fee` for payments and a transfer with `fee 296, tax 46`, consistent with `fee` including GST. The rounding mode isn't documented.

**Decision.** Model `fee` as inclusive of `tax`. The generator computes `base_fee = round_half_up(amount × bps / 10000)`, `tax = round_half_up(base_fee × 18 / 100)`, `fee = base_fee + tax`, all in integers. The S2 fee check allows ±1 paise on `tax` and flags wider gaps as `fee_anomaly`.

**Alternatives.** `fee` exclusive of tax (contradicts the transfer sample). Banker's rounding (no evidence either way).

**Consequences.** To be checked against real test-mode rows in Phase 7. If wrong, only the generator and the S2 check change; the settlement invariant (`Σ credit − Σ debit`) doesn't depend on it.

---

## ADR-005: Settlements derived from recon rows

**Context.** The settlement fetch endpoints are "coming soon" in test mode, and recon rows carry `settlement_id` and `settlement_utr`.

**Decision.** `Settlement` objects are derived by grouping recon rows on `settlement_id`: `amount = Σ(credit − debit)`, `fees = Σ fee`, `tax = Σ tax`, `utr` = the rows' common `settlement_utr` (null if absent or inconsistent, with a validation warning).

**Alternatives.** Depend on `GET /v1/settlements` (unavailable in test mode).

**Consequences.** The settlement invariant holds by construction for derived settlements; the real check is Loop B (settlement vs bank). When live-mode settlement data is available, the adapter can compare derived and reported amounts.

---

## ADR-006: Dashboard starts plain; shadcn/ui added in Phase 8

**Context.** Phase 0 needs an empty Next.js + Tailwind app; the dashboard screens are Phase 8.

**Decision.** Scaffold with `create-next-app` (App Router, TypeScript, Tailwind, ESLint) and nothing else. Add shadcn/ui when the screens are built.

**Alternatives.** Initialise shadcn/ui now (components and config that would sit unused for weeks and drift).

**Consequences.** Phase 8 starts with a short setup step.

---

## ADR-007: Starlette test client uses `httpx2`

**Context.** The installed Starlette warns that using `httpx` with its test client is deprecated in favour of `httpx2`.

**Decision.** Use `httpx2` as the dev dependency for API tests.

**Alternatives.** Keep `httpx` and silence the warning.

**Consequences.** No warning noise in test output; no runtime dependency change.

---

## ADR-008: Confidence in basis points, not floats

**Context.** The plan gives `confidence ∈ [0, 1]`, and also says no floats in the core.

**Decision.** `MatchProposal.confidence_bps` is an int from 0 to 10,000. Ratios elsewhere in the core use the same `Bps` type. Floats are allowed only in `concord.synth` (distribution draws, converted to paise before use) and `concord.eval` (metrics). A test scans the other packages' source for float literals, `float`, `Decimal`, true division and `datetime.timestamp()`.

**Alternatives.** Float confidence (breaks the "no float" rule and makes thresholds compare inexactly). `Decimal` (exact but slower and easy to mix with floats).

**Consequences.** Thresholds are written as integers (`9_500` for 0.95). The dashboard divides for display.

---

## ADR-009: Ledger and bank amounts in rupees, recon in paise

**Context.** Merchants' ledgers and bank exports show rupees with decimals; the Razorpay API returns paise.

**Decision.** Each adapter reads its source's native unit. Rupee strings are parsed exactly with integer arithmetic (`parse_rupees`), accepting an optional `₹` or `INR` marker and commas only in valid Indian (`1,23,456`) or Western (`123,456`) grouping. Anything else (`1,50`, `1 2.50`, more than two decimals) is rejected, not guessed. JSON numbers are read as their original text (`parse_float=str`) so they never pass through a binary float. Writers emit plain `123456.78`.

**Alternatives.** Paise everywhere in our own CSVs (less realistic; hides the parsing problem real data has).

**Consequences.** The generator writes rupees for the ledger and bank, paise for recon, so synthetic files look like the real thing.

---

## ADR-010: Bank lines get positional ids

**Context.** Bank statements carry no stable line id, but the eval needs to name bank records in `truth.json`.

**Decision.** Each data row gets `bnk_<line>` (1-based, header excluded, debits included in the count). A credit line is dropped as a duplicate only when every column matches an earlier line (extra columns such as a bank transaction id included, running balance and transaction date too) and the balance didn't move by this credit since the line before. Two genuine postings of the same amount on the same day usually leave different balances; when a debit in between brings the balance back, the chain from the previous line still shows the second posting, so it's kept. This assumes oldest-first statements, which is what the generator writes. Dropped duplicates record both rows' positions. A line with neither or both of debit and credit, a negative amount, or more or fewer cells than the header is reported as an issue, not skipped; so is a row the CSV reader rejects (an oversized field), without stopping the import. If the balance is blank, a repeat line can't be told from a genuine second posting, so both are kept and the pair is reported as an issue.

**Alternatives.** Hash of the line content (two identical genuine credits would collide). An id column (real exports don't have one).

**Consequences.** Ids depend on line order, so the generator must write lines in a fixed order. Re-sorting a statement changes its ids.

---

## ADR-011: Settlement invariant verified on real data in Phase 7

**Context.** The plan asks Phase 1 to confirm `settlement.amount == Σ credit − Σ debit` against real test-mode data. That needs Razorpay test keys and seeded payments, which are Phase 7 work.

**Decision.** Phase 1 verifies the invariant against the documented API samples and a hand-built fixture, and marks it **(to verify)** in `DOMAIN.md`. Phase 7 checks it on real rows; if it fails, a new ADR records the real relationship.

**Alternatives.** Pull the Razorpay seeding forward into Phase 1 (blocks on keys and the Checkout capture question).

**Consequences.** Until Phase 7, the generator is the only producer of settlements, and it follows the documented convention.

---

## ADR-012: Names and types in the models

**Context.** A few plan names clash with Python or leave room for drift.

**Decision.**
- The plan's `Exception` model is `ReconException`, so it doesn't shadow the builtin.
- Enums are `StrEnum`s, so they serialise as their plain string values.
- `RazorpayTxn` adds `payment_id`, `method`, `credit_type`, `on_hold`, `settled` and `raw` to the plan's fields; `settled_at` is optional (unsettled rows).
- `ReconException` adds `amount_at_risk` (paise), used to sort the review queue.
- `ProposedJournalEntry` adds `category`, so every explained delta names its cause.
- All models are frozen and forbid unknown fields.

**Alternatives.** Follow the plan's names exactly (shadowing `Exception` invites bugs in `except` clauses).

**Consequences.** The dashboard and API use these names.

---

## ADR-013: Generator structure and determinism

**Context.** Every dataset must be reproducible from `(preset, seed, N)` on any machine, and the eval sweeps one noise knob at a time.

**Decision.**
- **Scoped streams.** Randomness comes from `random.Random` streams seeded with the string `concord:<seed>:<scope>:<mechanism>`, where the scope is the entity being generated (`order:17`, `settlement:2026-11-12`, `bank:<settlement id>`). String seeds hash with SHA-512, so they don't depend on `PYTHONHASHSEED`. Each mechanism always draws, even at probability 0. Changing one knob, or one order's fate, therefore never shifts another order's or another mechanism's draws; a test checks that turning disputes off leaves the ledger file and every payment unchanged.
- **Ids** are derived from `sha256(seed, scope, prefix, n)`, not from a shared stream, so they stay stable too.
- **Integer sampling.** Order amounts come from a weighted histogram of rupee ranges (`amount_buckets_rupees`) sampled with integer draws. No `exp`/`log`, so the bytes can't differ between C libraries. Mappings such as `method_mix` are sampled in sorted key order, so key order in a config file doesn't matter.
- **Snapshot day.** Exports are taken on an `as_of` day: the last order day plus `snapshot_lag_days` (default 2) business days, recorded in `truth.meta.as_of`. Each order's fate (full refund, partial refund, dispute) is drawn before the snapshot day is applied, and a follow-up event that would fall after it hasn't happened yet: it is left out and nothing happens in its place. So a refund not yet issued leaves a plain payment, a split payment with only some legs refunded so far books what's refunded, and a dispute without its release stays open (`dispute_hold`). Settlements due after it stay unprocessed (no UTR). Each payout draws whether it waits for the next settlement, and batches are formed over every settlement that will be paid out, processed yet or not; a batch whose value date is after the snapshot day, or that waits for a settlement that doesn't exist yet, is in transit and not on the statement. Ids are drawn whether or not the event is visible. Together these make a later snapshot of the same seed only add to an earlier one (a property test checks it): statement lines and recon rows up to the earlier day are identical. Both are `unsettled` exceptions. A final carry whose rows net to less than zero is `unsettled` with its absolute amount at risk, since Razorpay recovers it from a later payout; one that nets to exactly zero is `unsettled` with nothing at risk.
- **Content-keyed bank draws.** Bank-side draws are scoped by what the line is (`credit:<first settlement id>`, `stray:<settlement id>`, `charge:<day>`), never by its position in the statement, so changing lag or stray volume doesn't move duplication or noise onto other lines.
- **Validated config.** `SynthConfig` rejects an empty or unpriced `method_mix`, bad amount buckets and zero price points. `config.json` is written with sorted keys.
- Orders run 12 a day by default, so 500 orders produce about 30 settlements, enough for Loop B to mean something.
- Settlements follow a T+2 business-day cycle with weekends and a configurable holiday list (the defaults are illustrative, not an official calendar). A settlement whose net would be zero or negative carries forward.
- `check_dataset` reads every dataset back through the real adapters and checks the truth partition, every balance, duplicate positions and originals, and that nothing (ledger rows, recon rows, settlements, any statement line, debits included) post-dates the snapshot day. A truth group naming a record that isn't in the files is reported, not a crash. `make-dataset` refuses to write a dataset that fails it, and invalid parameters (including non-finite mix weights, and amounts or bucket weights too large to sample exactly) are rejected before generation.

**Alternatives.** One global RNG (any knob change reshuffles everything). `lognormvariate` amounts (platform `exp`/`log` can differ by an ulp). NumPy generators (extra dependency for no gain at this scale).

**Consequences.** The generator creates a few `random.Random` objects per order, about 0.7 s for 5,000 orders. The `GENERATOR_VERSION` in `truth.json` changes whenever output for the same parameters changes.

---

## ADR-014: What ground truth calls a match

**Context.** Some cases are hard but arithmetically exact; others must go to a human. The eval needs one rule.

**Decision.** A truth **match** is a group whose amounts balance exactly with records that exist: full and split payments; refunds booked in the ledger (the ledger amount is net of refunds, with the refunded amount in `meta`); won disputes (hold and release); batched, UTR-less, garbled or late bank credits. A truth **exception** is anything where the books genuinely disagree or a counterpart is missing: orphans on each side, partial payments, lost disputes, stray adjustments, short bank credits and unprocessed settlements. Duplicated export rows are listed separately.

Ambiguity is not a truth property: a batched credit where two subsets of settlements fit is still one true match. But the plan requires the matcher to abstain when more than one subset fits, so the eval (Phase 4) computes ambiguity itself. It enumerates the valid subsets for each Loop B truth match under a fixed window owned by the eval (so a matcher can't look safer by narrowing its own window), and scores an auto-accept of an ambiguous case as an **unsafe accept** even when it happens to pick the true subset. Membership accuracy and safe abstention are reported separately.

**Alternatives.** Treat partial refunds as exceptions (the plan lists them as hard Loop A cases, not as books that disagree). Mark ambiguous batches as exceptions (would reward a matcher for guessing less, not for being right).

**Consequences.** The `partial_refund` and `fee_anomaly` categories exist for the matcher and agent to use, but the generator doesn't produce them as truth exceptions yet. A fee-anomaly knob can be added when the S2 fee check needs test data (Phase 3).

---

## ADR-015: Bank-side conventions in the generator

**Context.** Real narrations vary by bank, and a batched payout carries one reference.

**Decision.** Narrations come from a handful of NEFT/RTGS templates naming the payer (`RAZORPAY SOFTWARE PVT LTD`), with the UTR upper-cased as banks print it, and the same UTR in the `ref_no` column half the time. A batched credit carries the first settlement's UTR. Narration noise truncates, re-cases or prefixes the text, which can cut the UTR off. Stray credits (IMPS/UPI from other payers, interest) and weekly bank charges (debits, skipped by ingest) fill out the statement.

**Alternatives.** Per-bank formats (more realism than the matcher needs now; can be added as templates).

**Consequences.** UTR matching has to cope with case, truncation and one UTR standing for several settlements.

---

## ADR-016: Loop A matches whole orders, keyed from strongest to weakest

**Context.** A ledger entry can correspond to several recon rows: split payments, refunds, and dispute holds and releases. The plan lists these under S2 (arithmetic) and S3 (many-to-many). Receipts in the ledger can be mistyped, and many orders share catalogue prices.

**Decision.**
- Recon rows are first grouped into orders with a union-find: payments by `order_id`, refunds to the payment they refund (falling back to `order_id`), dispute rows to each other by `dispute_id` and to the payment their description names (`pay_…`). A ledger entry matches one whole group, never part of one. Loop A therefore has no subset search and no S3 rules: split payments and refunds are arithmetic over a known group, accepted in S2.
- Keys, strongest first: the Razorpay order id the ledger recorded; the receipt exactly; normalised (`INV-000123` = `inv000123` = `INV-123`); without its prefix (`000123`); at edit distance 1. An order id is authoritative: an entry that records one never falls back to its receipt, and an order claimed by id is never offered to another entry's receipt.
- A pair is accepted only if the amounts balance to the paise, the dates fit, and the pairing is unique on both sides. A receipt claim counts against uniqueness even when it doesn't balance, since that entry may be the true owner with a partial payment.
- Edit-distance-1 receipts are a fallback with extra conditions: the first payment within `fuzzy_receipt_window_days` (3) of the entry, and no other order nearby with the same amount. A shared catalogue price is no evidence. The fallback also applies when a receipt was mistyped into another order's receipt and doesn't balance with it.
- An exact receipt match is not accepted while an unclaimed order one edit away balances too and was paid at least as close to the entry's date. The receipt itself may be the typo.
- A receipt with no letters or digits (`---`) gives an empty normalised key and never matches anything, not even exactly: the same punctuation on both sides identifies nothing. Edit-distance matching needs keys of at least 4 characters; one edit on a shorter key is another receipt, not a typo.
- S1 is an exact key (order id or exact receipt) to a single payment of the same amount; everything else Loop A accepts is S2.
- In the residue, an order with a refund that doesn't balance is `partial_refund`; without one, a shortfall is `partial_payment` and an excess is `overpayment`. A refund whose payment isn't in the export is `orphan_payment`, and its diagnosis names the missing payment.

**Alternatives.** Amount-only matching across orders (too many equal prices; on `adversarial` it produced false matches between unpaid ledger entries and unbooked payments). Highest key tier wins without checking the other side (a typo into another order's receipt then steals that order). Blocking any exact match with a balancing near neighbour (removed six points of recall on `adversarial` to prevent one error in 200 runs).

**Consequences.** On generated data, Loop A's only remaining failure mode is an unpaid entry and an unbooked payment whose receipts are one edit apart, with an amount distinctive within three days. That's indistinguishable from a typo with the data available. The Phase 3 benchmark (10 seeds × 2,000 orders per preset) has exactly one such case, on `adversarial` seed 3: an unpaid entry with receipt `001392` and an unbooked payment for `INV-001393` at ₹1,999, 22 hours apart. Blocking it would need evidence the data doesn't have, so it stays as known residual risk and the eval lists it under failures. Linking dispute rows by the payment id in their description must be checked against real recon data in Phase 7.

---

## ADR-017: Loop B searches every subset size at once and abstains on ties

**Context.** A bank credit can pay out one settlement or several, its UTR can be missing, garbled or truncated, and a batched credit carries only the first settlement's UTR. The plan requires abstaining when more than one subset fits.

**Decision.**
- For each credit, one bounded search over settlements in its date window (value date 0 to `bank_max_lag_days` = 10 days after the settlement) finds every set that sums exactly to the credit, of any size. If the credit's UTR names a settlement (exactly, at edit distance 1, or as a truncation of at least 12 characters), that settlement must be in the set. Settlements another credit names by UTR are left out.
- A credit is matched only if exactly one set fits, the search finished within its caps, and no other credit's candidate sets use any of its settlements. A singleton is S1 (exact UTR) or S2 (garbled UTR, or amount and date only); two or more settlements are S3.
- A search counts as complete only if nothing was cut off. If the size cap cut off a set that could still reach (or, with slack, stay within) the amount, or the window had too many candidates to search, the search is incomplete. An incomplete search never yields a match, and it claims every settlement it looked at, so no other credit can take them meanwhile. When the search for a short payout is the one that stopped early, the diagnosis says one may still fit rather than that none does.
- Unprocessed settlements (no UTR) and those netting to zero or less are never candidates. Their UTRs are still indexed: a credit that names one stays unmatched rather than falling back to matching another settlement by amount.
- In the residue, a credit short of exactly one set of settlements by up to `max_deduction_paise` (₹500) becomes `unexplained_deduction`, with a proposed journal entry (Bank charges Dr) that passes the gate's arithmetic but stays in review. With an anchor, the search still looks for extra settlements within the tolerance, so "₹10 short of one" and "₹20 short of two" is a tie, not a proposal. Without an anchor, the credit must look like a Razorpay payout before a shortfall is proposed: either the narration names Razorpay, or its reference is a real settlement UTR, possibly garbled. Otherwise it's `orphan_bank_credit`. A reference that matches nothing isn't evidence, because IMPS and UPI references from other payers look just like UTRs.
- A zero-amount credit line is reported as `orphan_bank_credit`, never dropped. A run with a stage switched off says so in the diagnosis instead of blaming a competing credit.
- Narrations naming Razorpay separate settlement credits from other payers when classifying the residue. They never decide a match.

**Alternatives.** Single-settlement amount matching before the subset search. A test showed this accepts a credit of ₹30,000 against one settlement of ₹30,000 while ₹10,000 + ₹20,000 also fits. A search limited to two or more settlements has the mirror problem.

**Consequences.** Searches are capped (24 candidates, 6 per set, 8 solutions, 200,000 nodes). A capped search is never treated as unique. The eval's unsafe-accept metric (ADR-014) computes ambiguity with its own window, independent of these settings.

---

## ADR-018: The gate recomputes; later passes may accept earlier rules

**Context.** Every accepted match must pass the same gate, for the deterministic stages now and the agent later.

**Decision.**
- `gate.check(proposal, inputs, consumed, config)` is pure and trusts nothing in the proposal except its member list. It checks that members exist, aren't listed twice and aren't already matched. It checks the loop's shape (one ledger entry and at least one payment; or one bank credit and at least one processed, positive settlement), sign conventions, refunds pointing inside the match, and date windows. It recomputes the delta. A proposal's claimed delta must equal the recomputed one, and a non-zero delta passes only if categorised journal entries add up to it.
- A Loop A match must contain exactly one whole order. If it includes a payment, every refund and dispute row linked to that payment's order (`concord.match.orders`) must be in it too, so a match can't leave out the row that would unbalance it; and rows from separate orders (payments without order ids, say) can't be added up to fit a ledger amount.
- Journal entries are checked by direction, not just size. Each must move the loop's control account (Accounts receivable for Loop A, Razorpay settlements receivable for Loop B). Crediting it counts as +amount and debiting it as −amount, and the signed total must equal the delta. An entry booking a shortfall therefore can't explain an excess.
- Records whose id appeared twice with different contents (a conflicting duplicate from ingest) are held back, and so are settlements that any copy of such a recon row names, including a copy ingest dropped: that settlement is missing a row, so its total may be wrong. Ingest kept one copy, but nothing says it was the right one. Held records stay in play as competitors: a held credit still owns the settlement its UTR names, a credit whose UTR names a held settlement still searches for and claims the settlements it could batch with, and a held settlement or ledger entry still makes a tie. A short credit whose only fit includes a held settlement is a `duplicate`, not a bank-charge proposal. But no match containing one is accepted, and the gate refuses them. In the residue they're reported as `duplicate`, together with whatever they were competing with.
- The pipeline auto-accepts only proposals that pass with delta 0. Explained deltas stay in review in Phase 3; the agent's policy decides later.
- Each stage's pass repeats until it accepts nothing new, and a later pass also accepts earlier stages' rules. Consuming records in S2 can make an S1 pairing unique, for example when a typo'd entry finds its own order and frees the one it collided with. Proposals keep the stage of the rule that produced them; the funnel counts by rule stage.
- Ids are content hashes: `M<loop>-…` from the member set, `X<loop>-…` from category and records, `run_…` from the inputs, config and matcher version. The inputs fingerprint covers every field the matcher can read, raw fields included, plus the conflicts and the ingest issues, in a canonical order that doesn't depend on record order. A run keeps its ingest issues (rows ingest rejected, such as a zero credit), so a reviewer sees what never reached the matcher. The same inputs always give the same ids, and different inputs never share a run id.

**Alternatives.** Trust the proposal's delta (the agent could then claim a balance that isn't there). Strict one-rule-per-pass staging (loses matches that become unique late).

**Consequences.** On generated data the deterministic stages never produce a gate rejection; a property test asserts this, so a uniqueness bug surfaces as a test failure. The agent's rejections in Phase 5 use the same list.

---

## ADR-019: Results store and Phase 3 scoring

**Context.** Phase 3 needs a results store and a way to check its acceptance criteria before the Phase 4 eval harness exists.

**Decision.**
- `concord.store` has a `ResultsStore` protocol and a SQLite implementation. A run is stored once as canonical JSON, plus `matches`, `match_members` and `exceptions` tables for the dashboard's lookups. Runs are immutable: re-saving the same content is a no-op, and different content under the same run id is an error. Each save takes the write lock before looking for the run (`BEGIN IMMEDIATE`), so concurrent saves of the same run can't collide; reads take no lock, and opening an existing store only reads its schema version, so it never waits on another process's write. In-memory and empty paths are refused, because each call opens its own connection.
- `concord match` refuses `--db` and `--json` pointing at the same file, or at any of the dataset's files (`truth.json` and `config.json` included), by path or as a hard link.
- `concord.eval.score` computes precision, recall, match rate and its ceiling per loop as integer counts, shown in basis points rounded down.
- **Match rate** is records in accepted matches ÷ all records after dedupe, as EVAL.md defines it. The **ceiling** is the share of records in true matches. The rest are true exceptions no matcher should accept, so on `easy` the ceiling is about 98.9%, not 100%.
- A new category, `ambiguous_match`, covers Loop A cases where more than one counterpart fits or an order id is named twice. Truth never uses it; it exists so the matcher can say "I abstained" instead of picking an unrelated category.
- A second new category, `overpayment`, covers payments that exceed the amount due with no refund involved. Before it existed, these were filed as `partial_refund`, which DOMAIN.md defines as something else.

**Alternatives.** Defer the store to Phase 4 (the plan lists it under Phase 3). Use floats for ratios in scoring (the eval package is allowed floats, but integers keep reports reproducible to the digit).

**Consequences.** The fee check (GST identity always; rates when configured) is tested with hand-built cases rather than a generator knob, so the Phase 2 fixtures are unchanged. Phase 4 extends `score` with exception metrics, categories, value and workload.

---

## ADR-020: Eval harness v1: record-level exception metrics, the eval's own ambiguity check and a CI gate

**Context.** Phase 4 turns the Phase 3 scorer into the full metric set in EVAL.md, an ablation runner and a report, and adds the CI regression gate. Several definitions had more than one reasonable reading.

**Decision.**
- **Exception metrics are over records, not clusters.** A run's exceptions and ground truth's exceptions are cut differently (a payment tied between two ledger entries sits in two clusters), so they're compared record by record. A record is flagged if it's in any exception; exception precision is flagged records that are true exceptions, recall is true exceptions that were flagged.
- **Category accuracy is strict.** A flagged true exception counts as right only if every exception it appears in has its true category. A record caught in two clusters with different categories isn't credited for being right in one of them.
- **Ambiguity is the eval's, not the matcher's (ADR-014).** `concord.eval.ambiguity` counts the sets of settlements that sum exactly to a credit, using a 14-day window (the matcher's default is 10) and no size or node caps. It counts by meet in the middle and only gives up above 40 candidates, reporting those as "too crowded to check" rather than guessing. The only identity evidence it honours is an exact UTR, compared after normalising case and separators, in the credit's narration or reference column (other columns aren't evidence). A credit naming exactly one settlement must include it and no other credit may use it. Evidence that doesn't single one thing out counts for nothing: a UTR two settlements share, or a credit naming two settlements. A settlement two credits both name is contested, and both credits count as ambiguous. Accepts whose credit is too crowded to check are reported as **unchecked**, never as safe. A Loop B accept of an ambiguous credit is an **unsafe accept** even if the pick is right; a true Loop B match left unaccepted because its credit is ambiguous is a **justified abstention**.
- **Value** is the ledger amount of Loop A matches plus the bank credit of Loop B matches; **₹ in exceptions** sums each exception's amount at risk, so a record in two clusters counts in both.
- **Coverage before scoring.** Scoring (the full run and every ablation step) refuses to run unless ingest produced exactly the records ground truth partitions, each record sits in exactly one truth group, and the run counted them per kind, so an ingest that drops rows can't flatter a ratio (or turn every ratio into 0/0, which `bps` reads as 100%).
- **Pooling.** Per-preset numbers sum counts over seeds and then divide, with the worst seed shown beside precision and match rate.
- **Timing.** Each ablation step ingests its own copy of the inputs, because inputs cache indexes on first use and a later step mustn't get them for free. Records per second is the full step's ingest plus match.
- **The report's identity** (`eval_<hash>`) covers presets, seeds, n, match config and code, matcher and generator versions. Timings and the machine are recorded but don't change it, so every number except the timings repeats exactly on a rerun.
- **The unresolved-exceptions table** is sorted by ₹ at risk and cut at `--max-rows` (default 200) in the markdown, with the cut stated and a per-category summary above it. The JSON keeps every row.
- **Held-out seeds.** `concord eval` defaults to seeds 100–104. The committed report uses seeds 100–119 for all four presets. The matcher's settings were fixed in Phase 3 and nothing was tuned against these seeds.
- **CI gate.** `realistic`, seeds 0–2, 500 orders, deterministic stages, compared with `eval/baseline.json`. It fails if pooled precision or match rate falls more than 1 percentage point, compared as exact fractions of the stored counts (rounded rates could let a 1.006-point fall pass); recall is reported but not gated. It also fails if the CI eval counts no records. It runs in about 3 seconds and gives identical numbers on every machine, so `concord eval-baseline --update` is only for intended changes.

**Alternatives.**
- Cluster-level exception matching (needs a rule for pairing clusters that are cut differently, which would hide the very ties the matcher reports).
- Lenient category scoring (any matching cluster counts).
- Reusing the matcher's subset search for ambiguity, which would let a narrower matcher window or tighter caps make accepts look safe.
- Gating on per-seed numbers, which makes the gate brittle at 500 orders.

**Consequences.** The noise sweep and the 1k/10k/100k scale runs listed in EVAL.md are not in v1; the runner takes any preset, seed and size, so both are a loop over `run_dataset` when needed (Phase 9 at the latest). Per-stage throughput is shown as cumulative ablation timings, not separately timed stages. Generator version 4 didn't produce exact-paise ties between sets of settlements, so on its data the unsafe-accept count was 0 by construction of the data, not only by the matcher's care. ADR-021 adds a knob for them.

## ADR-021: A generator knob for exact-paise settlement ties

**Context.** ADR-020's unsafe-accept metric counts Loop B accepts of a bank credit that more than one set of settlements could pay. On generator version 4 it was 0 on every held-out dataset, but only because the data had no ties: a settlement total is the sum of many odd paise amounts, so two sets almost never add up to the same paisa. Real merchants do produce ties (a subscription business selling one plan, a day that happens to settle the same as last Tuesday), and an unanchored credit then can't be told apart by amount.

**Decision.** `NoiseConfig.tie_rate` (0 to 1; `easy` 0, `realistic` 0.03, `hard` 0.08, `adversarial` 0.15). For each settlement day the generator draws whether to make a tie. If so, it adds one extra order whose payment makes that day's settlement total equal, to the paisa, the most recent larger settlement from the previous 7 days.
- **The order is ordinary.** It's booked in the ledger as paid, paid once, and matched in Loop A. Its amount is the exact amount that nets to the gap after the fee and GST for its payment method (`concord.fees.amount_for_net`). It takes the next receipt and ledger numbers after the `n_orders` regular orders.
- **No tie in some cases.** None is made when the gap is under ₹10 or over the largest order amount, or when no order day settles on that day. None is made when the order day is after the snapshot day, so a later snapshot still only adds to an earlier one.
- **Draws are scoped to `tie:<day>`**, so the knob doesn't shift any other draw.
- **What else moves.** Generator version 5. The fixtures and the CI baseline are regenerated: realistic's match rate moved from 96.12% to 96.13%. `settlement_days` must now be at least 1: the generator settles a day's payments at mid-day, so T+0 had always settled evening payments before they existed, tie orders or not.

**Alternatives.**
- **Fixed-price days.** Making two whole days identical would need every order and every refund on both to line up, which almost never happens.
- **Changing an existing order's amount.** That rewrites records already drafted, and it's harder to keep a later snapshot additive.
- **A Razorpay adjustment row sized to close the gap.** The gap is often thousands of rupees, far bigger than any real fee correction, and the row would add a Loop A exception.

**Consequences.**
- **Ties now appear.** On the held-out report (seeds 100–119, 2,000 orders), the eval finds ambiguous credits on every preset except `easy`. It counts 47 unsafe accepts: 2 on `realistic`, 10 on `hard` and 35 on `adversarial`. It counts 113 justified abstentions: 17 on `hard` and 96 on `adversarial`. The matcher's pick was right in all 47, and Loop B still makes no wrong accept.
- **The 47 accepts aren't ties the matcher missed.** In each, the matcher sees one fitting set because it trusts evidence the eval doesn't count as identity:
  - **25 rest on the credit's own UTR, one character off** (`utr_edit1`, `subset_utr_edit1_anchor`). The near-miss UTR picks the settlement.
  - **The other 22** rest on an exact-UTR anchor plus a subset (7) or on amount and date alone (15). In all 22, another credit had already been given an alternative settlement, on similar evidence. In 9 of them a further alternative was also beyond the matcher's 10-day look-back (the eval looks back 14 days).
  So ADR-017's abstain-on-ties holds for the candidates the matcher considers. The open question is how much a one-edit UTR, or a settlement already given to another credit, should narrow them. That's a matcher decision for later. This change leaves the matcher alone, so the metric reports what the Phase 3 matcher does.
- Each tie adds one order, so a `tie_rate` dataset has slightly more than `n_orders` orders.

## ADR-022: The controller agent: deterministic evidence, a model that proposes, a policy that decides

**Context.** Phase 5 adds the controller agent over the matcher's residue. Its target is the gap between the matcher's match rate and the ceiling on `hard`. On tuning seeds 0–9 of `hard`, 239 true Loop A matches were left unaccepted. Most of them were receipt typos that the matcher was right to refuse. A typo that turns one order's receipt into another order's real receipt makes the receipt ambiguous. A near-miss receipt is no evidence when another order nearby has the same amount. And chains of these leave a payment claimed by two entries. Once the matcher has finished, though, many of those records are left over on both sides, and a ledger entry and an order can pick each other out among the leftovers. The local model (`qwen3.5:9b` through Ollama on the RTX 4060) answers a structured request in about 3–6 seconds. Asked to judge a typo pair on its own, it rejected the true match.

**Decision.**
- **The evidence is deterministic** (`concord.agent.evidence`). A Loop A candidate is a leftover ledger entry and a leftover whole order that:
  - balance to the paisa;
  - have receipts within 2 edits, compared normalised and without prefixes;
  - have the order's first payment between 5 minutes before and 60 minutes after the ledger entry (the exact gap, not rounded to minutes);
  - pass the gate's date checks;
  - don't contradict the ledger: an entry that names its order explicitly (as the matcher's order-id tier reads it) pairs only with that order.
  The pairing is **unique** when neither side has any other such partner among the leftovers. Some pairings are **blocked**: they are still candidates, and still count as rivals of other pairings, but can never be auto-resolved. A pairing is blocked when it contains a quarantined record, its order has a fee anomaly or rows that disagree, or another ledger entry names its order. Quarantined records stay in the search for this reason: a quarantined entry may be the real partner of a clean payment. So do the copies ingest dropped as conflicting duplicates (a ledger row or Razorpay row with the same id and different content): each copy's amount and order count as a rival, so a pairing that only one of the copies would allow is never unique.
- **The policy decides** (`concord.agent.policy.judge`). `AUTO_RESOLVED` needs all of these:
  - the gate passes with zero delta;
  - the proposal is a candidate, unblocked and unique;
  - the ledger entry's status is `paid`;
  - the model's confidence is at least 8,000 bps.
  Anything else goes to `NEEDS_REVIEW` with the proposal attached and the reasons listed. The model can veto an auto-resolution by asking for review, and that veto is counted (*declined*), but it can never accept anything on its own say-so.
- **Why those thresholds** (seeds 0–9 only). With a 3-day window, as the matcher's fuzzy rule uses, the unique pairings were 175 right and 54 wrong on `hard`. The wrong ones were an unpaid entry and an unbooked payment that happened to share an amount, with receipts a digit or two apart and payments hours or days away. Every right pairing had its payment 0–16 minutes after the entry. With a 60-minute window the count was 221 right and 1 wrong on `hard`, and 814 right and 5 wrong on `adversarial`. All 6 wrong ones had a ledger entry marked `open` or `partially_paid`. Every right one was `paid`, or `cancelled` (a payment after a cancellation, which needs a human anyway). Requiring `paid` leaves 213 right and 0 wrong on `hard`, and 775 right and 0 wrong on `adversarial` (counted in a single pass over the matcher's residue, before any model call; no tuning-seed pairing was blocked).
- **The model sees only what it can help with.** Exceptions are clustered when they share a record or when a candidate pairing joins them, so an orphan entry and its orphan payment are one case. A Loop A cluster goes to the model only if the evidence has a candidate for it, and a Loop B cluster only if its credit fits more than one set of settlements. Everything else goes to review with the matcher's diagnosis and no model call. On `hard` that is about 16–25 calls per 2,000-order dataset.
- **The loop is bounded.**
  - Per cluster: at most 4 model turns and 3 tool calls.
  - Per run: at most 5,000 model requests, then the remaining clusters are `UNRESOLVED` (budget). Every request counts, the retry and cache hits included, so a run stops at the same place whether or not its replies were cached. A turn that sent no request (the budget ran out first) isn't counted as a step.
  - At most 3 passes over the residue, because resolving one pair can make another unique (typo chains).
  - The reply is one JSON object validated by Pydantic. An invalid reply gets one retry that quotes the error, then the cluster goes to review.
  - The model proposes one match at a time, and only from the case in front of it: a Loop A proposal may use only the cluster's records and its candidates' records, and a Loop B one only the cluster's records. So a decision on one case can't accept another case's pairing, or override the model's veto on it.
  - Every proposal goes through the gate, a suggestion for review included, so a reviewer is never shown a pairing that breaks an invariant.
- **Tools** (`concord.agent.tools`) are read-only and take one string each: `search_candidates`, `get_settlement_breakdown`, `compute_delta` (runs the gate on a hypothetical match), `find_subsets`, `lookup_ledger` and `parse_narration`. `parse_narration` is the deterministic UTR tokeniser, not the model. The case file already contains `search_candidates`' result, so most clusters need one turn.
- **Loop B is review only.** Every credit the matcher left with more than one fitting set is a tie the eval counts as ambiguous. The agent writes the diagnosis and attaches its proposal, but never auto-resolves Loop B.
- **When the model is down,** the first failed request stops all further requests. A connection that drops mid-reply, or a reply that isn't valid UTF-8 or JSON, counts as down. Every cluster that wasn't sent to the model goes to `NEEDS_REVIEW` with "(agent unavailable)" added to its diagnosis, whatever order the clusters were handled in. The run completes and the deterministic matches are unchanged. `concord eval --llm-down` and `concord match --llm-down` simulate this.
- **Determinism.** Requests are keyed by a SHA-256 of the provider, model, the provider's inference settings (Ollama's host and context length), messages, schema and sampling options (temperature 0, seed 0). Replies are cached in `.concord/llm-cache/` (not committed). A rerun answers from the cache, and `--llm-replay` refuses fresh calls, treating a miss as the model being down. The report records the agent version, a hash of the policy and the model name. The run the agent extends gets its own run id, derived from the matcher's run id, the agent version, the policy, the model and the result, and keeps the matcher's as `base_run_id`; so both can be stored.
- **The provider interface** (`concord.llm.Provider`) has one implementation for now, Ollama over its HTTP API, with output constrained to the reply's JSON schema. `CONCORD_LLM_PROVIDER` selects `ollama` (default) or `none`. Hosted providers can be added behind the same interface.

**Alternatives.**
- **Add the residue pairing to the matcher.** That would be faster and needs no model. But it relaxes identity (receipts up to 2 edits apart, accepted only because nothing else among the leftovers fits), so it belongs after the matcher, where its accepts are counted separately and every one has a reviewable trace.
- **Let the model decide.** In the first trial the model rejected the true match it was shown. A 9B model's judgment is not something an accepted match should rest on.
- **A free-form tool loop with no pre-run search.** That costs a turn per cluster for the same first step, and a small model sometimes skips it.

**Consequences.** The agent's lift is bounded by the deterministic evidence: it can't resolve what the evidence doesn't find. Its value is the reviewable diagnosis, the veto, the gated proposal attached to every case it can't auto-resolve, and an honest count of each. The 60-minute window and the `paid` requirement are tuned to checkout payments; a merchant using payment links (paid hours or days later) would need a wider window, and the false accepts that come with it. On held-out seeds 100–119 the agent auto-resolved 380 pairs on `hard` with 1 false accept (0.26%), raising the match rate from 90.67% to 91.58%, and 1,379 on `adversarial` with 1 (0.07%), from 80.39% to 83.82%. Both false accepts are the same case, an entry whose real payment was in a dispute exception; EVAL.md describes it and the rule that would have blocked it.

## ADR-023: The audit log: one hash chain per run, replay from the log alone

**Context.** Phase 6 adds the audit trail (PLAN.md section 9). Every stage decision, gate verdict, model request and reply, agent tool call and human action must be recorded so that tampering is detectable, and `concord replay` must rebuild a run and show it is byte-identical.

**Decision.**
- **One chain per run.** Each event stores `prev_hash` and `hash = sha256(prev_hash + canonical_json(event))`. The event is its sequence number, timestamp, run id, actor, action and payload; canonical JSON has sorted keys, no spaces and UTF-8 as is. A run's first event follows 64 zeros. Verification names the first event that no longer fits, so an edit, a deletion, an insertion or a reordering is caught at that event. Human review decisions are appended to the run's chain after `run_finished`.
- **What a run records**, in order: `run_started` (versions, the match config and its hash, the SHA-256 of each input file, and the agent's provider, model, settings, version and policy); `match_accepted` for each deterministic match; `gate_rejected` for each blocked proposal; with the agent, `llm_exchange` for each model request (the request hash and the reply, or why there was none), `agent_decision` for each case with every step (model reply, tool call and result, gate verdict, policy verdict), and the agent's own matches and gate rejects; `exception_raised` for each exception left; and `run_finished` with the result's SHA-256 and counts. Every event of a recording carries the same timestamp, the moment it was recorded, in UTC. An agent run without a model (`CONCORD_LLM_PROVIDER=none`) is recorded with provider `none` and replays as one.
- **The log lives in the results store.** `audit_events` is a STRICT, WITHOUT ROWID table in the same SQLite file (so a sequence number can't be stored as 1.5, and `(run_id, seq)` is a row's only identity: no write can replace a row by its rowid), behind triggers that refuse UPDATE and DELETE and refuse any INSERT that isn't the next event of its run following the run's last hash (which also stops `INSERT OR REPLACE`, whose implicit delete fires no trigger). The triggers stop accidents; the chain catches anyone who goes around them. The schema goes to version 2, and a version-1 store is upgraded in place.
- **Recording is one transaction.** A run's input blobs, its result and its first events are written together, so nobody sees a result without its log, and a refused recording leaves nothing behind. A result saved earlier without a log is rewritten in its current form before the log seals it. A review reads the end of the chain and appends to it inside the same write lock, so two reviewers at once both land. Recording a run that is already recorded is a no-op if its events are the same, and refused if they aren't: a reformatted input file parses to the same records and the same run id, but its hash in `run_started` differs, and keeping the first log would make it lie about the second recording's inputs.
- **The inputs are hashed as files.** The CLI reads each file's bytes and decodes them without newline translation, so the hash in `run_started` is the file's own SHA-256 and the stored blob reproduces the file exactly.
- **Replay needs only the database.** The input files are stored as content-addressed blobs (checked against their hash on every read), and the model's replies are in the log itself, inside the chain. Replay verifies the chain, reads the inputs and the config back, reruns the matcher and the agent with a provider that answers each request from the logged replies (a logged failure is replayed as a failure, so a model-down run replays too), rebuilds the events and compares them one by one, then compares the rebuilt result's JSON with the stored result byte for byte. It never calls the model.
- **Replay compares content, not timestamps.** The chain covers the timestamps, so they can't be changed undetected, but a replay happens at another time, so it compares each event's actor, action and canonical payload.
- **Verification without a rerun** (`concord verify`) checks more than the hashes: every row must read back as a well-formed event (a corrupt row is reported, not a crash), the log must start with `run_started` and have exactly one `run_finished` (a log cut short before it fails), only well-formed human review decisions (an exception the run raised, accept or reject, a named reviewer) may follow it, and the stored result's exact bytes must be the ones whose hash `run_finished` records.
- **Commands:** `concord match --db` records the run, its inputs and its log; `concord replay <run_id> --db` rebuilds and compares; `concord verify <run_id> --db` checks the log without rerunning; `concord review <run_id> <exception_id> accept|reject --reviewer --db` appends a human decision (an event only: nothing moves).

**Alternatives.**
- **One global chain across runs.** It would also order runs against each other, but concurrent recordings would contend for its head and a run's events would interleave with others'. Per-run chains are independent, and each run's log can be verified and replayed alone.
- **Replay from the reply cache, as the plan's wording suggests.** The cache is local, uncommitted and outside the chain. With the replies in the log, a replay works on another machine, and a forged reply is a forged event.
- **Not storing the inputs.** Replay would then need the dataset directory, and would depend on files that might have changed; the hashes in `run_started` would only detect that, not fix it.

A review of the first version found twelve problems, all fixed with a test that fails on the code before the fix: the no-model agent run recorded as a matcher run, events after `run_finished` and a log cut short going unnoticed, a fractional sequence number and `INSERT OR REPLACE` getting past the table, a reformatted input silently keeping the first recording's hashes, newline translation changing the input hashes, a review and a recording racing for the chain's end, a non-UTC review timestamp failing its own verification, an empty outage message failing replay, a corrupt row crashing verification, and a schema version stored as `01` looping on open. A second review of those fixes found more, also fixed with failing tests first: a row could still be replaced through its rowid, a malformed review (no decision, a list for an exception id) passed or crashed verification, a stored result with extra whitespace passed and an unreadable one crashed, an agent run could be recorded without its settings, a refused recording kept its input blobs, a recording with no events saved its result, and reading files without newline translation broke CSVs with old Mac line endings (the CSV readers now split on any line ending).

**Consequences.** A chain is self-certifying: someone with write access to the file can rewrite an event and recompute every hash after it. Replay still catches a forged reply or decision, because the rebuilt run then differs from the stored result; forging consistently means rewriting the result too. Removing the last review decisions is not detectable either, since what is left is still a well-formed log. Anchoring each run's head hash outside the file (printing it, signing it, or publishing it) would close both gaps and is left for later. A log for a 2,000-order run is a few thousand events and grows with the agent's steps; that's fine in SQLite. Replay checks the same code version: a log recorded by another version reports the version difference along with whatever differs.

## ADR-024: The Razorpay test-mode run: Checkout for payments, a resumable manifest, a synthesised bank side

**Context.** Phase 7 must reconcile one real test-mode settlement end to end through the same pipeline as the synthetic data (PLAN.md section 12). A payment can't be made through the API alone in an ordinary account, the test-mode payout to the bank is stubbed, and test settlements arrive on Razorpay's schedule, not ours.

**Decision.**
- **Two clients, split by what they may do.** `ReconClient` only reads: recon rows, an order's payments, orders by receipt, a payment's refunds, a settlement. `TestModeSeeder` creates orders, captures payments and issues refunds, and refuses a transport whose key isn't `rzp_test_`. Loading keys refuses any other key id too, without echoing it, and so does loading a manifest. Ids that go into URL paths must be letters, digits and underscores. The HTTP transport refuses redirects, since urllib would forward the credentials to the new location.
- **Recon is fetched one page per day, and a page that might be cut short is an error.** The docs leave unclear whether `count` and `skip` count rows or settlements (DOMAIN.md), and paging in the wrong unit skips or repeats rows. A page holding as many rows, or as many settlements, as `count` (1,000) might be the first of several under one reading or the other, so the pull stops there instead of guessing. A smoke run's rows are far fewer.
- **Payments go through Checkout.** `concord razorpay seed` creates the orders through the Orders API and writes a local page (served on 127.0.0.1 by `concord razorpay checkout`) with a Pay button per order, using Checkout with the public key id only. A person pays each order with a test method (Netbanking, any bank, then Success); no real money moves. `capture` then captures what was authorized and issues the planned refunds through the API.
- **The plan covers each fate at least once:** mostly plain payments, one full refund, one partial refund, and one order left unpaid (an orphan ledger entry). Amounts are drawn from the seed, partly at catalogue price points, partly with paise.
- **Every step is resumable, including after a lost reply.** A manifest in the run directory (`.concord/razorpay/<tag>/`, not committed) records each order, payment and refund as soon as it exists, so running a step again skips what is done. A write whose reply never arrived may still have happened, so before creating an order the seeder looks it up by receipt and adopts it if it is the planned one, and what has been refunded is read back from Razorpay each time rather than from the manifest. A refund is therefore never issued twice, and one that failed is issued again (with a new receipt) instead of being counted. The manifest keeps each refund's status; failed refunds are left out of the ledger and of the rows `pull` waits for. Run tags are at most 20 ASCII letters and digits, so every receipt fits Razorpay's 40 characters.
- **`pull` waits for the settlement.** It fetches recon rows for every IST day from the first order to today, and polls until each captured payment and refund is in a settlement with a UTR (30 minutes by default; rerun to keep waiting). The wait runs until its deadline, polling at most every `--poll` seconds. It keeps whole settlements that hold this run's rows, so their totals stay intact; rows from other activity on the account in those settlements are kept and labelled in ground truth: a payment (with its refunds) as an orphan payment at risk for what wasn't refunded, a dispute row as a dispute hold, anything else as an adjustment. It also tries `GET /v1/settlements/:id` for each settlement and records the reply or the error: where it answers, the report compares its amount with Σ credit − Σ debit, which checks the settlement invariant against Razorpay's own figure.
- **The bank side is synthesised** from the settlements with the generator's bank-statement code and a preset's bank noise (`realistic` by default), because the test payout is stubbed. Unprocessed settlements and those that net to zero or less get no credit, as in the generator.
- **`build` refuses** if any of the run's rows isn't in a processed settlement (with a UTR), so a pull that timed out can't pass. It then **writes `ledger.csv`** (the merchant's books, from the manifest: refunds booked, the unpaid order open), `bank.csv`, `truth.json` and `config.json`, so the directory is an ordinary dataset that `concord match` reads. It then runs the matcher, scores it against the ground truth and writes `report.md`.
- **The run passes** when at least one real settlement is matched to its bank credit exactly as ground truth has it, with no wrong match anywhere.
- **The report checks the domain facts marked "to verify":** whether each payment's `credit = amount − fee`, whether its fee and tax fit ADR-004's formula at some whole-bps rate (and which), whether refunds debit exactly their amount, and whether every settlement has a UTR.
- **A simulated settlement, labelled, when the real one hasn't landed.** Test settlements run on the account's settlement schedule, which the docs don't state (T+2 working days is Razorpay's usual default for a new account), and instant settlements need the feature enabled per account: on the test account the on-demand call was refused with "Instant Settlements is not enabled for this merchant". So that a run can be reported before then, `concord razorpay simulate` reads each captured payment (amount, fee, GST, method, time) and each refund from Razorpay, read-only, and writes a separate dataset (`<run>/simulated/`) whose rows sit in one made-up settlement: id `setl_SIM…`, UTR `SIM…`, settled at 10:00 IST two working days after the last row. A `SIMULATED.json` marker beside it names which fields are made up and which came from Razorpay, and `build` puts "SIMULATED settlement" in the report's title and a banner under it. The rows' credit and debit are computed from amount and fee, so the report says the net checks hold by construction there; only the fee and GST check is evidence. The real `recon.json` is never written by `simulate`, and the real report replaces the simulated one when `pull` finds the settlement.
- **Offline first.** `concord.razorpay.testing.FakeRazorpay` is an in-memory stand-in for the endpoints Concord uses, with fees by ADR-004's formula. The tests run the whole flow against it, and the HTTP transport against a local server. No test reaches Razorpay.

**Alternatives.**
- **The server-to-server payment API.** Razorpay enables it per account on request, and it would put card or UPI details through Concord. Not something to depend on.
- **Driving Checkout with a headless browser from the script.** That adds a browser dependency for a step done once per run, and Checkout's page isn't a contract. The manual pass is a few minutes.
- **Payment Links.** They still need a browser to pay, and their payments arrive without the order receipt the ledger keys on unless the link is tied to an order.

A review of the first version found ten problems, all fixed with a test that fails on the code before the fix: credentials forwarded on a redirect, an order or refund whose reply was lost being created again (or blocked by its receipt), recon paging in a unit the docs may not use, resuming `seed` with another account's key, a timed-out pull still passing `build`, failed refunds booked as done, outside refunds and dispute rows given the wrong exposure or category, the wait ending a poll early, and run tags that made receipts too long.

**Consequences.** The live run (`2612180442`) seeded six orders, five were paid with test wallets and captured, and two were refunded (one fully, one ₹499 of ₹1,499). Razorpay hadn't settled them when the report was due, so `docs/results/razorpay-test-run-simulated.md` reconciles them through a simulated settlement: it passes, with every paid order matched and the unpaid one left as an orphan ledger entry. Phase 7's acceptance criterion, a *real* settlement reconciled, is met only when the real settlement lands and its report replaces the simulated one. The real fees already answer one question: on all five payments `fee − tax` is exactly 2.00% of the amount, so `fee` includes GST as ADR-004 assumes, but GST was one paisa lower than round-half-up on the two amounts with paise (₹1,930.50 and ₹2,829.50; DOMAIN.md), inside the S2 check's ±1 paisa tolerance. The fake models the API as documented, so the first live run is where any difference shows: refund rows' fields, the fee rounding, how soon a test settlement is processed. Each would be fixed in the adapter or the fake, not the matcher. The live run's report is meant to be copied to `docs/results/` once it passes.

## ADR-025: The dashboard: server-rendered screens over a loopback API

**Context.** Phase 8 adds the four dashboard screens (PLAN.md section 11): run overview, exception queue, match explorer and audit timeline, with accept and reject buttons that only write an audit event. The plan names Next.js, Tailwind and shadcn/ui, read-only against the API. (ADR-024 is the Razorpay test-mode run in PR #10.)

**Decision.**
- **The API serves screens, not tables.** `concord.api.views` builds each screen's data from a stored run (overview, queue, record detail with the match's arithmetic, audit page), as Pydantic models with paise and basis points as integers. The run's inputs are read back from the store's blobs (ADR-023), so the explorer can show any record's fields without the dataset directory. A loaded run is cached under a fingerprint of everything it's built from (label, stored result, first audit event, extras), so a store edited or replaced on disk is read afresh even if its timestamp is kept; review decisions are read from the log on every request.
- **Viewing never writes.** Reads open the store in SQLite's read-only mode: an older store is shown as it is (a version-2 store has no extras, so no timing or precision) rather than upgraded, and a file that isn't a Concord store is refused untouched. Only a review opens it for writing.
- **The explorer's arithmetic is the gate's.** Recon rows are signed with the gate's `signed_gross` (a refund is money out whatever its columns say) and journal entries count by their effect on the loop's control account (`journal_effect`), so an entry booked the wrong way shows as unexplained instead of cancelling out. A record is fetched with its id as a query parameter, because ledger ids can contain `/` or be `..`.
- **Amounts in the browser are exact or refused.** The web parses responses refusing any number a JavaScript number can't hold exactly (one past 2^53 paise, ₹90 trillion) and sums and formats paise with BigInt, so nothing is rounded silently.
- **The browser never calls the API.** Pages are React server components that fetch from the API on the server; the review and verify buttons are server actions. The API binds to 127.0.0.1 and has no sign-in, so a reviewer's name is what the form says: enough for a local demo and the recorded video, not for a shared deployment, which would need real identities before review decisions mean anything.
- **Reviews only append.** Accept or reject calls `record_review`, the same path as `concord review`: one `review_decision` event on the run's chain. The queue shows each exception's latest decision; the run's result, matches and amounts don't change, and a test checks that.
- **Side data in `run_extras`.** Precision needs ground truth and throughput needs a timing, and neither belongs in a run's result or hash chain (one isn't known to the matcher, the other isn't deterministic). `concord match --db` records them in a new table: when the run was recorded, how long matching took, and `truth.json` as a blob when the dataset has one. The first recording wins. The store goes to schema version 3 and older stores are upgraded in place; runs recorded before this show "not measured" and "no ground truth".
- **No shadcn/ui.** The screens need a card, a badge, a table and two buttons, which are a few lines of Tailwind each. shadcn would add Radix, class-variance-authority and a generated component tree to maintain for no visible gain. The charts are CSS bars (one series per chart, labelled values, no float maths on money).
- **`scripts/demo.sh`** installs, generates a realistic and a hard month, records both (the hard one with `--llm-down`, so the outage is on screen), replays both runs byte for byte (and stops if it doesn't find both), builds the dashboard and serves it. It refuses ports something already listens on, waits for its own servers to answer, and stops both if either exits. `DEMO_AGENT=1` adds the agent with the local model.
- **Throughput is matching time.** `concord match --db` times the matcher and, if asked, the agent: reading the inputs before and printing or scoring after don't count. The web's `dev` and `start` scripts bind to 127.0.0.1 like the API, since the dashboard can write review events.

**Alternatives.**
- **The browser calling the API through a Next.js rewrite.** It works, but exposes the API's write endpoint to any page in the browser and needs CORS thought; server actions keep the API private to the Next.js server.
- **Computing precision in the dashboard from the dataset directory.** It would break as soon as the directory moved, and a store copied to another machine would lose its numbers.

## ADR-026: The submission package: final eval, noise sweep, scale run and generated README numbers

**Context.** Phase 9 finishes the submission (PLAN.md section 14): a five-minute video, the final eval at scale and a repo ready to make public. It is done when the video is recorded, the repo is public and the README's numbers match the latest report. The first two are the maintainer's to do; this ADR covers what the code and docs need for them. EVAL.md listed two experiments not yet run: the noise sweep and the scale test.

**Decision.**
- **The final numbers are two reports over the same held-out datasets.** `reports/final-heldout-matcher` runs the deterministic stages alone on an otherwise idle machine, so its timings are fair. `reports/final-heldout` runs the same 80 datasets (four presets, seeds 100–119, 2,000 orders) with the agent, replaying the model's saved replies from the Phase 5 run. Replay makes the agent's numbers reproducible without a GPU, but its timings measure the cache, not the model, so throughput in the README comes from the matcher report. The replayed run made no new model calls and matched the Phase 5 report on every reconciliation result (its timings and cache counts differ, as replay should make them), which also confirms nothing since Phase 5 changed the agent's results.
- **The README's results block is generated, and tests keep it honest.** `concord headline` builds `docs/results/headline.json` from the two reports. It refuses reports whose presets, seeds, order counts, versions or matcher configs differ, an agent report without agent runs or a matcher report with them, and any pair that isn't exactly one run per preset and seed of the same dataset and matcher run. It then rewrites the block between two markers in the README, checking the markers before it writes either file. `tests/unit/test_experiments.py` fails if the block differs from what the committed summary renders, or if the summary's numbers differ from the committed markdown reports; `concord headline --check` does the first from the command line.
- **The noise sweep raises one knob at a time.** `concord sweep` takes each of the 14 noise knobs that `adversarial` turns on, sets it to 0, 25, 50, 75 and 100% of its `adversarial` value with every other knob at `realistic`, and pools five held-out seeds (100–104) of 2,000 orders at each point: 350 datasets. It runs the deterministic stages only. With the agent, every new dataset would need fresh model calls, about 15 hours on the local GPU; the agent's contribution is measured on the presets instead.
- **The scale run sizes datasets by records, not orders.** `concord scale` aims at about 1k, 10k and 100k records using the `realistic` ratio of 2.19 records per order, runs each size three times on an idle machine and keeps the median of each stage, and for end-to-end throughput the median of each repeat's total, so a single slow run doesn't set the number.
- **Charts are static SVG written by hand.** `concord charts` draws the ablation, the sweep and the scale chart with no plotting dependency: the README renders them on GitHub, and the video shows them full screen. Bars start at zero, colours follow a fixed order, and each value is labelled once.
- **The dashboard GIF is five screenshots of the demo store**, assembled with Pillow through `uv run --with pillow`, so Pillow isn't a project dependency.

**Alternatives.**
- **Measuring the agent across the sweep.** Too slow on this machine (above), and the sweep's job is to show which kind of noise costs the matcher most, which the deterministic stages answer.
- **Timing the agent run.** Replayed replies return in microseconds, so the agent run's records per second would flatter the system; a live run's would mostly measure the GPU.
- **Optimising the first stage before the scale run.** At 100k records its near-miss receipt check grows faster than the data (below). The fix is an index over near-miss keys; it is a matcher change late in the project, and the run at the plan's sizes still finishes in minutes, so it is reported, not fixed.

**Consequences.** Throughput depends on the machine and varies between runs by 10–25%; the numbers carry the CPU they were measured on and should be read as rough. The first stage's near-miss check is the scaling limit: see `docs/results/scale.md`.

## ADR-027: The dashboard's look: one accent for "needs a person", a light and a dark theme

**Context.** The Phase 8 screens worked but read as a default admin template. The submission video and the README show them, and a reviewer should see at a glance what a run reconciled and what it left for a person.

**Decision.**
- **One accent colour with one meaning.** Orange marks what needs a person: money at risk, records left for review, the review queue's count. Matched work is a neutral warm grey, and status colours (good, warning, bad) stay reserved for states. The funnel and the money bar follow the same rule, and every bar keeps its name and value beside it, so nothing rests on colour alone.
- **Dark by default, light on request.** The theme follows the system setting until someone picks one with the toggle; the choice is kept in `localStorage` (`concord.theme`). An inline script in `<head>` sets `data-theme` before first paint, as the Next.js guide on preventing a flash before hydration describes, so the root layout reads no cookie and the pages stay prerendered. The toggle's icon is chosen by CSS from `data-theme`, so the server and the browser render the same HTML.
- **Type and controls.** Instrument Sans for text and figures, Geist Mono in small capitals for labels, and pill buttons, after the owner's site.
- **Streamlined screens.** The overview leads with the match rate and a "needs a person" panel that links to the queue; run details, accuracy and agent counts fold away. The review queue opens on what's still to review, filters by category and pages 20 at a time, so a decision drops out of view once it's made. The explorer list marks matched and exception records with a dot and a text label for screen readers.
- **A working tool, not a showcase.** Finance teams use it daily, so screens carry plain titles (Runs, the run's name) and no taglines, decorative flourishes or footer copy.
- **Tabs renamed** to Review queue and Audit log, the words a reviewer would use; the routes are unchanged.

**Alternatives.**
- **A cookie read on the server.** It would avoid the inline script but make every page request-bound.
- **A component library (shadcn/ui).** The screens need a handful of controls; a few Tailwind utilities (`pill`, `field`, `eyebrow`) cover them without the dependency.

**Consequences.** Light and dark each have their own values, checked by eye on every screen at desktop and phone widths. The README's screenshots and GIF were re-recorded in the dark theme, with one light-theme frame in the GIF.
