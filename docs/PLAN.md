# Concord — AI Finance Controller for payment reconciliation

> Razorpay AI Buildathon · Track 04 (AI Finance Controller)
> Owner: Aditya Panda · Plan v1 · Dec 2026

---

## 0. Working rules (read first)

**Concord** is an AI agent that closes the payment-reconciliation loop for an Indian merchant on Razorpay. This file is the source of truth for scope, architecture and phases.


1. **Start by documenting, not coding.** Phase 0 creates `docs/CONVENTIONS.md`, `docs/ARCHITECTURE.md`, `docs/DOMAIN.md`, `docs/EVAL.md` and `docs/DECISIONS.md` (an ADR log) from this plan. Get them reviewed before writing code.
2. **Work one phase at a time.** Each phase has acceptance criteria. Don't start the next phase until the current one's criteria pass and its tests are green. At the end of each phase, stop and summarise what changed, what's left, and any decisions to log.
3. **Determinism is a feature.** Every run must be reproducible from `(seed, config, code version)`. No hidden randomness, no wall-clock-dependent logic in the matcher.
4. **Money is integers.** All amounts are in **paise as `int`**. Never use floats for money, anywhere, including in tests and the dashboard API.
5. **Concord never moves money.** It reads data and proposes matches and journal entries. It has no write access to any payment API. This is a hard design constraint, not a TODO.
6. **The LLM proposes, arithmetic decides.** No match is accepted on LLM say-so alone. Every accepted match must pass deterministic amount and date checks.
7. **Be honest in the metrics.** The eval report must show failures and unresolved exceptions, not just a headline accuracy number.
8. Log every non-obvious design choice in `docs/DECISIONS.md` (context → decision → alternatives → consequences).

---

## 1. What we're building and why

### The problem
A merchant on Razorpay sees money in three places that never line up cleanly:

1. **Their own books**: orders or invoices in their system (the internal ledger).
2. **Razorpay**: payments, refunds, adjustments and disputes, grouped into **settlements**. Each settlement nets out Razorpay's fee and the GST on that fee.
3. **The bank statement**: lump-sum credits, often batched, with messy narrations and sometimes a missing or garbled UTR.

Finance teams reconcile these by hand in spreadsheets. It's slow, error-prone, and the hard cases (partial refunds, batched credits, deductions nobody explained) eat most of the time.

### The product
Concord ingests all three sources, matches them automatically, explains every match with evidence, and leaves a short, prioritised queue of exceptions for a human. Every one has a plain-English diagnosis and a proposed resolution.

### The Track 04 bar (must be visibly met)
- Closes one finance-ops loop (reconciliation) end to end.
- Runs across a batch of at least 50 synthetic records. We'll do 500–5,000 to make it credible.
- Reports **throughput, measured accuracy, match rate** and an **honest list of unresolved exceptions**.
- Submission: a **public repo**, a **5-minute pitch video** and an **architecture** document or diagram.

### The positioning line for the pitch
> "Deterministic matching does the 90% that's arithmetic. A bounded AI agent handles the messy 10%, and it can't make up a match, because every proposal has to pass the books."

---

## 2. Domain primer (put this in `docs/DOMAIN.md`)

### Money flow
```
Customer pays  →  Payment (pay_…) captured against Order (order_…, receipt = merchant's ID)
               →  Razorpay deducts fee + GST on fee (18%)
               →  Captured payments, minus refunds, adjustments and dispute holds, roll into a Settlement (setl_…)
               →  Settlement is paid out to the merchant's bank with a UTR
               →  Bank statement shows one credit line (amount, date, narration, maybe UTR)
```

### Razorpay facts we rely on (verified Dec 2026)
- `GET /v1/settlements/recon/combined?year=&month=[&day=]` returns every transaction settled in that window: payments, refunds, transfers and adjustments. `year` and `month` are required; `day` is optional.
- Recon rows carry, among others: `entity_id`, `type` (payment/refund/transfer/adjustment), `debit`, `credit`, `amount`, `fee`, `tax`, `settlement_id`, `settlement_utr`, `order_id`, `order_receipt`, `dispute_id`, `credit_type`. All amounts are in **paise**.
- A recon row can appear before its settlement is processed, so **`settlement_utr` can be empty**. The matcher must handle this.
- In **test mode**, settlements are created automatically from the test balance and reach `processed` in about two minutes. They can be reconciled with the Recon API and come with a **mock UTR**. The bank payout itself is stubbed, and `settlement.processed` webhooks still fire.
- There is no "create settlement" API. Settlements happen on the settlement cycle.
- The `GET /v1/settlements` fetch endpoints are marked "coming soon" for test mode, so don't depend on them in test mode.

### Identity rules
- Recon row `credit − debit` is the net effect of that row on the settlement.
- **Settlement invariant:** `settlement.amount == Σ(credit) − Σ(debit)` over its recon rows. This holds whether fees and tax are already netted into `credit` or listed separately. Confirm against real test-mode data in Phase 1 and pin it down in DOMAIN.md.
- Bank credit for a settlement should equal `settlement.amount`. Several settlements can arrive as one bank credit, so this becomes a subset-sum problem.

---

## 3. Scope

### In scope: two reconciliation loops
- **Loop A (transaction level):** internal ledger entry (order or invoice) ↔ Razorpay recon row(s). Handles partial payments, multiple payments per order, refunds, partial refunds, disputes and adjustments.
- **Loop B (cash level):** Razorpay settlement(s) ↔ bank statement credit(s). Handles batching, missing or garbled UTRs, date lag, and unexplained deltas.

Closing both loops means every rupee is traced from the merchant's order through to their bank. That's the "closes the loop" claim.

### Out of scope (say so explicitly in the README)
- Moving money, issuing refunds, or writing back to Razorpay.
- Actual GST filing, and full accounting-ledger (double-entry) posting. We **propose** journal entries as JSON only.
- Multi-currency. INR only.
- Live-mode keys. Test mode and synthetic data only.

---

## 4. Architecture

```
                 ┌──────────────────────────── Sources ────────────────────────────┐
                 │  Internal ledger (CSV/JSON)   Razorpay Recon API   Bank stmt CSV │
                 └──────────────┬──────────────────────┬───────────────┬────────────┘
                                ▼                      ▼               ▼
                        ┌──────────────────── Ingest + Normalise ───────────────────┐
                        │  adapters → canonical models (paise ints, UTC dates, IDs)  │
                        │  validation, dedupe, schema checks                          │
                        └──────────────────────────────┬─────────────────────────────┘
                                                       ▼
   ┌──────────────────────────────── Matching pipeline (deterministic) ──────────────────────┐
   │  S1 exact keys → S2 rules (fee/GST/refund arithmetic) → S3 many-to-many (subset-sum)     │
   │  each stage emits MatchProposal{members, rule, confidence, evidence}                     │
   │  → Invariant gate (amount balance, date window, no double-use of a record)               │
   └──────────────────────────────────────────────┬──────────────────────────────────────────┘
                                                  ▼ residue
   ┌──────────────────────────────── Controller agent (bounded) ─────────────────────────────┐
   │  per exception: investigate with read-only tools → hypothesis → proposed resolution     │
   │  step budget, tool budget, token budget; must pass the same Invariant gate              │
   │  outcome: AUTO_RESOLVED (policy-allowed) | NEEDS_REVIEW (with diagnosis) | UNRESOLVED   │
   └──────────────────────────────────────────────┬──────────────────────────────────────────┘
                                                  ▼
          Audit log (append-only, hash-chained)  ·  Results store  ·  Eval harness  ·  API  ·  Dashboard
```

### Stack
- **Core:** Python 3.12, `uv` for env and deps, Pydantic v2 for models, SQLite for the store (single file, easy to demo; keep the store behind an interface so Postgres is a swap). Polars for batch ops if needed.
- **Matcher:** pure Python first. Put the subset-sum search behind an interface so it can later be swapped for a faster implementation (e.g. a C++ extension) if profiling justifies it.
- **LLM:** a provider interface with two implementations:
  - `ollama` (default, **free**, runs locally, e.g. a Qwen or Llama instruct model on an RTX 4060)
  - `anthropic` / `openai` (optional, behind an env var)

  The LLM only sees the residue, so calls per run are few. Cache all LLM responses keyed by prompt hash so eval reruns are free and deterministic.
- **API:** FastAPI.
- **Dashboard:** Next.js + Tailwind + shadcn/ui, read-only against the API.
- **Tests:** pytest, Hypothesis (property-based), a golden-file regression set.
- **CI:** GitHub Actions running lint (ruff), type checks (mypy or pyright, strict on `core/`), tests, and a small eval run that fails the build if match accuracy regresses past a threshold.

### Repo layout
```
concord/
├── README.md
├── docs/  PLAN.md  CONVENTIONS.md  ARCHITECTURE.md  DOMAIN.md  EVAL.md  DECISIONS.md  architecture.png
├── concord/
│   ├── models/        # canonical Pydantic models
│   ├── ingest/        # adapters: ledger CSV, razorpay recon, bank CSV
│   ├── razorpay/      # thin test-mode client + seeding scripts
│   ├── synth/         # synthetic generator + noise model + ground truth
│   ├── match/         # S1, S2, S3 stages + invariant gate
│   ├── agent/         # controller agent, tools, policy, budgets
│   ├── llm/           # provider interface, ollama/anthropic impls, cache
│   ├── audit/         # append-only hash-chained event log + replay
│   ├── store/         # SQLite repo layer
│   ├── eval/          # metrics, runners, report generation
│   └── api/           # FastAPI app
├── web/               # Next.js dashboard
├── tests/             # unit, property, golden, integration
├── data/              # generated datasets (gitignored except small fixtures)
└── scripts/           # make_dataset.py, run_eval.py, seed_razorpay.py, demo.sh
```

---

## 5. Canonical data model (`concord/models/`)

All money in **paise (`int`)**, all timestamps UTC `datetime`, all IDs `str`.

- `LedgerEntry`: `id`, `receipt`, `customer_ref`, `amount_due`, `created_at`, `status`, `meta`
- `RazorpayTxn` (one recon row): `entity_id`, `type`, `credit`, `debit`, `amount`, `fee`, `tax`, `order_id`, `order_receipt`, `settlement_id`, `settlement_utr | None`, `dispute_id | None`, `created_at`, `settled_at`
- `Settlement`: `id`, `amount`, `fees`, `tax`, `utr | None`, `created_at`, `txn_ids`. This is derived by grouping recon rows when the fetch API isn't available.
- `BankCredit`: `id`, `value_date`, `amount`, `narration`, `utr_extracted | None`, `raw`
- `MatchProposal`: `id`, `loop` (A/B), `members` (typed refs), `stage`, `rule`, `confidence` ∈ [0,1], `evidence` (structured), `delta` (paise, must be 0 or explained)
- `Exception`: `id`, `loop`, `records`, `category`, `diagnosis`, `proposed_resolution`, `status`, `agent_trace_id`
- `ProposedJournalEntry`: `debit_account`, `credit_account`, `amount`, `memo`, `links`. For example, "Bank charges a/c Dr ₹412 against settlement setl_X shortfall".
- `AuditEvent`: `seq`, `ts`, `run_id`, `actor` (stage/agent/human), `action`, `payload`, `prev_hash`, `hash`

---

## 6. Synthetic data generator (`concord/synth/`): the foundation of the eval

The generator is what makes "measured accuracy" real. It emits all three sources **plus a ground-truth file** saying which records truly belong together and what the correct exception categories are.

### Generation process
1. Simulate N orders over D days. Draw amounts from a realistic distribution (log-normal; many small, few large), payment methods (UPI, card, netbanking, wallet) and per-method fee rates. Fee rates are **config parameters**, not hardcoded. GST is 18% on fee.
2. Simulate payments against orders: most paid in full, some split across multiple payments, some partial, some failed and retried.
3. Simulate refunds (full and partial), disputes (funds held, then won or lost) and adjustments.
4. Group into settlements on a T+N cycle with holidays. Emit recon rows in the **same schema as the real Recon API** so the same ingest adapter handles real and synthetic data.
5. Emit the bank statement, with batching and narration templates.

### Noise model (each knob 0–1, set per difficulty level)
| Knob | What it does |
|---|---|
| `batching_rate` | several settlements credited as one bank line |
| `utr_missing_rate` / `utr_garble_rate` | UTR absent from the narration, or has a transposed or missing character |
| `narration_noise` | truncation, upper/lowercase churn, bank-specific prefixes (NEFT/IMPS/RTGS-style) |
| `date_lag_days` | bank value date drifts 0–3 days from settlement date, plus holiday shifts |
| `receipt_mismatch_rate` | merchant's receipt ID differs in the ledger (prefix, typo, leading zeros) |
| `partial_refund_rate`, `dispute_rate`, `adjustment_rate` | harder Loop-A cases |
| `unexplained_delta_rate` | small bank-side deductions or rounding with no record (true exceptions) |
| `orphan_rate` | ledger entries with no payment and bank credits with no settlement (true exceptions) |
| `duplicate_rate` | duplicated rows in an export (must be deduped, not double-matched) |
| `tie_rate` | an extra order sized so a settlement's total equals an earlier one's to the paisa, so amounts alone can't tell which a bank credit paid (ADR-021) |

Difficulty presets: `easy`, `realistic`, `hard`, `adversarial`. Every dataset is fully defined by `(preset, seed, N)`.

### Ground truth (`truth.json`)
- `matches`: sets of record IDs that truly belong together, for both loops.
- `exceptions`: records that **should not** be auto-matched, with their true category (orphan, unexplained deduction, duplicate, and so on). Matching these wrongly counts as a false positive.

---

## 7. Matching pipeline (`concord/match/`)

Each stage only sees records not yet consumed by an earlier stage. Every proposal must pass the **invariant gate** before it's accepted.

### S1: Exact keys (confidence 1.0)
- Loop A: `order_receipt` ↔ ledger `receipt` (after normalisation), `order_id` links.
- Loop B: `settlement_utr` ↔ UTR extracted from the bank narration, with exact amount equality.

### S2: Rule-based arithmetic (confidence 0.9–0.99)
- Loop A: ledger amount equals the sum of an order's payments minus refunds; receipt fuzzy-normalisation (strip prefixes and zeros, small edit distance) only with exact amount agreement.
- Loop B: amount match within a date window when the UTR is missing; UTR match with edit distance ≤ 1 **and** exact amount (handles garbling).
- Fee and GST reconstruction: verify `fee` and `tax` are consistent with configured rates (flag anomalies; don't silently accept).

### S3: Many-to-many (confidence by uniqueness)
- Loop B batching: find subsets of unmatched settlements in a date window whose amounts sum exactly to a bank credit.
  - Bounded subset-sum: window-limited candidate sets, DP or meet-in-the-middle over paise, with a hard cap on candidates and time.
  - **Uniqueness check:** if more than one subset fits, don't guess. Send it to the agent or a human with all candidates listed. Confidence falls with the number of valid subsets.
- Loop A: one ledger entry ↔ multiple payments (split payments), and refunds linked back to the original payment.

### Invariant gate (non-negotiable, property-tested)
- Amounts balance exactly (`delta == 0`), or the delta is fully explained by linked records or a proposed journal entry with a category.
- Dates fall within configured windows.
- **No record is used in two accepted matches.**
- Sign conventions are respected (refunds and debits reduce).

---

## 8. Controller agent (`concord/agent/`)

This is the "AI" part. It handles only the residue, and it's **bounded and gated**.

### Loop per exception cluster
1. **Triage:** classify the exception (candidate categories: batched credit ambiguity, missing UTR, unexplained deduction, orphan ledger entry, orphan bank credit, partial refund, dispute hold, duplicate, fee anomaly).
2. **Investigate** with **read-only tools**:
   - `search_candidates(record, window, amount_tolerance)`
   - `get_settlement_breakdown(settlement_id)`
   - `compute_delta(record_ids)`
   - `find_subsets(target_amount, candidate_ids)`
   - `lookup_ledger(receipt_like)`
   - `parse_narration(text)`, where the LLM extracts UTR, counterparty and reference hints
3. **Propose:** a `MatchProposal`, a `ProposedJournalEntry` for an explained delta, or "no safe resolution" with a diagnosis.
4. **Gate:** the proposal goes through the same invariant gate. If it fails, it's recorded as a rejected hypothesis in the trace.
5. **Policy decides the outcome:**
   - `AUTO_RESOLVED` only if invariants pass **and** the evidence is unique (a single valid subset, for example) **and** confidence ≥ threshold.
   - Otherwise `NEEDS_REVIEW` with a one-paragraph plain-English diagnosis and the proposed action.
   - `UNRESOLVED` if the budget runs out, recorded honestly.

### Bounds
- Max steps per exception (e.g. 8), max tool calls, max tokens, wall-clock cap per run.
- The LLM output must be **structured JSON validated by Pydantic**. If it's invalid, retry once, then fall back to `NEEDS_REVIEW`.
- **One failure handled gracefully, shown in the demo:** for example, the LLM server is down or times out. The run completes, deterministic matches are unaffected, the residue is marked `NEEDS_REVIEW (agent unavailable)`, and the audit log records it.

### Guardrails to measure
- **Agent false-accept rate:** how often an agent proposal that passed the gate was still wrong against ground truth. This should be near zero. If not, tighten the policy.
- **Hallucination rejects:** proposals the gate blocked. Report the count. It shows the gate earning its keep.

---

## 9. Audit trail (`concord/audit/`)
- Append-only event log in SQLite. Each event stores `prev_hash` and `hash = sha256(prev_hash + canonical_json(event))`, so tampering is detectable.
- Every stage decision, agent tool call, LLM prompt hash and response, gate verdict and human action gets an event.
- `concord replay <run_id>` rebuilds the result from the log and the cached LLM responses, and asserts it's byte-identical. Show this in the video.

---

## 10. Evaluation (`concord/eval/` and `docs/EVAL.md`)

### Metrics (per loop, per difficulty, per seed)
- **Match precision:** of auto-accepted matches, the fraction that are exactly correct per ground truth.
- **Match recall:** of true matches, the fraction auto-accepted.
- **Match rate:** the fraction of records reconciled automatically (the Track 04 headline).
- **Exception precision and recall:** are the true exceptions the ones flagged?
- **Accuracy by category,** so each exception type is visible.
- **Throughput:** records per second, end to end and per stage, on a stated machine.
- **Human workload:** exceptions per 1,000 records and the review queue size.
- **Agent metrics:** false-accept rate, gate rejects, budget exhaustion count, mean steps per exception.
- **Value metric:** ₹ reconciled automatically vs ₹ left in exceptions.

### Experiments
1. **Ablation:** S1 only → +S2 → +S3 → +agent. Shows what each layer buys.
2. **Noise sweep:** match rate and precision as each noise knob rises.
3. **Scale:** throughput at 1k / 10k / 100k records.
4. **Held-out:** tune thresholds on seeds 0–9, report on seeds 100–119, never tuned on.
5. **Real-data smoke test:** run on actual Razorpay test-mode recon data (Phase 7). It's small, but proves the adapter works on the real schema.

### Output
`reports/<run_id>/report.md` and JSON. Include a table of the **unresolved exceptions**, each with its diagnosis. The bar explicitly asks for this list. Don't hide it.

---

## 11. Dashboard (`web/`)
Four screens, read-only:
1. **Run overview:** match rate, precision, ₹ reconciled vs in exceptions, throughput, and a stage-by-stage funnel.
2. **Exception queue:** sorted by ₹ at risk. Each row shows category, diagnosis and proposed resolution, with accept/reject buttons that only write an audit event (no money moves).
3. **Match explorer:** pick any record and see its match, the rule that fired, the evidence and the arithmetic.
4. **Audit timeline:** the hash-chained event log for a run, with a "verify chain" button.

Keep it clean and fast. It's the video's main visual.

---

## 12. Razorpay test-mode integration (`concord/razorpay/`)
- A thin client using `rzp_test_` keys from `.env`. Never commit keys; add `.env.example`.
- `scripts/seed_razorpay.py`: create test orders and payments, plus some refunds.
  - Payment capture in test mode normally goes through Checkout. Phase 7 must work out the simplest reliable seeding path (e.g. automating the hosted test Checkout, or the test-mode S2S flow if available) and log it in DECISIONS.md.
- Wait for the auto-created test settlement to reach `processed` (optionally listen for the `settlement.processed` webhook), then pull `GET /v1/settlements/recon/combined` for that day.
- The bank side is synthesised from the settlement (the test payout is stubbed) using the same noise model.
- The **main eval uses the synthetic generator**, which emits rows in the identical schema. The test-mode run is the realism check.

---

## 13. Phases, deliverables and acceptance criteria

Target: about 4 weeks part-time. Phases 0–4 are the minimum viable submission. Phases 5–8 make it stand out.

| Phase | Deliverable | Done when |
|---|---|---|
| **0. Docs and skeleton** (1–2 days) | `docs/CONVENTIONS.md`, the docs set, repo layout, uv project, CI with lint/type/test, empty FastAPI and Next.js apps | CI green on an empty test; docs reviewed by Adi |
| **1. Domain and models** (2 days) | Canonical models, ingest adapters for all three sources, DOMAIN.md finalised with the settlement invariant | Adapters round-trip fixture files; property tests: money is always int, no float anywhere in `core/` |
| **2. Synthetic generator** (3 days) | Generator, noise knobs, presets, `truth.json`, `make_dataset.py` | Same seed gives byte-identical output; invariants hold on clean (noise = 0) data; easy/realistic/hard datasets checked in as small fixtures |
| **3. Deterministic matcher** (4 days) | S1, S2, S3 and the invariant gate; results store | On `easy`: precision 1.0, match rate ≥ 98%. Hypothesis tests: no record double-used, every accepted match balances |
| **4. Eval harness v1** (2 days) | Metrics, ablation runner, `report.md` with the unresolved-exceptions table | Report generated for the 3 presets × 5 seeds; numbers in README |
| **5. Controller agent** (4–5 days) | Tools, Ollama provider plus cache, policy, budgets, structured outputs, graceful LLM-down path | On `hard`: agent lifts match rate over S1–S3 with false-accept rate ≤ 0.5% on held-out seeds; LLM-down test passes |
| **6. Audit and replay** (2 days) | Hash-chained log, `concord replay`, chain verification | Replay is byte-identical; tampering with one event is detected |
| **7. Razorpay test-mode run** (2–3 days) | Seeding script, recon pull, smoke-test report | One real test-mode settlement reconciled end to end through the same pipeline |
| **8. Dashboard and polish** (4 days) | Four screens, README, architecture diagram, demo script | `scripts/demo.sh` runs a full demo from a clean clone in < 5 minutes |
| **9. Submission** (2 days) | 5-min video, final eval at scale, repo cleanup | Video recorded; repo public; numbers in README match the latest report |

---

## 14. Testing strategy
- **Unit:** each matcher rule, narration parser and fee/GST calculation.
- **Property-based (Hypothesis):** for any generated dataset:
  - accepted matches always balance
  - no record is used twice
  - totals are conserved (Σ inputs = Σ matched + Σ exceptions)
  - the pipeline is deterministic for a fixed seed
- **Golden files:** a fixed set of tricky hand-written cases (batched credit with two valid subsets, garbled UTR, partial refund after settlement, dispute hold then reversal). Their expected outputs are locked.
- **Integration:** the full pipeline on a small realistic dataset, run in CI.
- **Regression gate in CI:** the build fails if precision or match rate on the CI eval drops by more than 1 percentage point.

---

## 15. Submission package
- **README:** the problem in three lines, a GIF of the dashboard, a headline numbers table (match rate, precision, throughput, false-accept rate), a quick start, and the architecture diagram link.
- **Architecture:** `docs/ARCHITECTURE.md` plus the diagram (pipeline, agent loop, gate, audit).
- **5-minute video outline:**
  1. 0:00–0:30 The pain: three sources, none match, finance team in spreadsheets.
  2. 0:30–1:30 Live run on a `realistic` batch. Funnel from S1 to S3 to the agent; match rate and ₹ reconciled.
  3. 1:30–2:30 One hard exception: a batched bank credit with a garbled UTR. The agent investigates, finds the unique subset, the gate verifies the arithmetic, and it's accepted with evidence.
  4. 2:30–3:15 One the agent **refused**: two valid subsets, so it goes to a human with both options. Then the LLM-down failure, handled gracefully.
  5. 3:15–4:15 Eval: the ablation chart, the noise-sweep chart, held-out precision, the unresolved list.
  6. 4:15–5:00 Audit replay (byte-identical), design principles, what's next.

---

## 16. Phase 0 checklist

Phase 0 only:
1. Create the repo layout from section 4.
2. Set up the uv Python project (3.12) with ruff, pyright, pytest and hypothesis.
3. Set up an empty FastAPI app and an empty Next.js + Tailwind app in `web/`.
4. Add a GitHub Actions CI workflow.
5. Write `docs/CONVENTIONS.md` with the working rules from section 0 and the repo conventions.
6. Draft `docs/ARCHITECTURE.md`, `docs/DOMAIN.md`, `docs/EVAL.md` and `docs/DECISIONS.md` (with ADR-001 for the stack choice) from this plan.

No matching or generator code in Phase 0. Finish with a summary and a list of open questions before Phase 1.
