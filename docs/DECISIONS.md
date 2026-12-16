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
