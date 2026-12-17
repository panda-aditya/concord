# Architecture

Concord ingests three sources, matches them with a deterministic pipeline, hands the residue to a bounded agent, and records every decision in a hash-chained audit log. The LLM proposes; arithmetic decides.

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

## Components

| Package | Responsibility | Depends on |
|---|---|---|
| `concord.models` | Canonical Pydantic models: `LedgerEntry`, `RazorpayTxn`, `Settlement`, `BankCredit`, `MatchProposal`, `Exception`, `ProposedJournalEntry`, `AuditEvent`. Money is `int` paise; time is UTC. | — |
| `concord.ingest` | Adapters from ledger CSV/JSON, Razorpay recon JSON and bank CSV to models. Validation, dedupe with a record of what was dropped, settlement derivation by grouping recon rows. | models |
| `concord.razorpay` | Test-mode only (ADR-024): a read-only client (recon rows, an order's payments, a settlement), a separate seeder for test orders, captures and refunds, the resumable seeding steps, and the smoke run that builds a dataset around real recon rows. `testing.FakeRazorpay` stands in for the API offline. | models, ingest, synth, match, eval |
| `concord.synth` | Seeded generator for all three sources plus `truth.json`, with a noise model and difficulty presets. Emits recon rows in the real API schema so the same adapter reads both. | models |
| `concord.match` | S1, S2, S3 stages and the invariant gate. Each stage sees only unconsumed records and emits `MatchProposal`s. | models |
| `concord.agent` | Controller agent over the residue: triage, read-only tools, proposals, policy. Bounded by step, tool, token and wall-clock budgets. | match, llm, models |
| `concord.llm` | Provider interface (`ollama` default; `anthropic`/`openai` optional), structured-output validation, response cache keyed by prompt hash. | — |
| `concord.audit` | Append-only event log with `hash = sha256(prev_hash + canonical_json(event))`, chain verification and replay. | models, store |
| `concord.store` | Repository interface with a SQLite implementation (Postgres is a swap). | models |
| `concord.eval` | Metrics against ground truth, the eval's own ambiguity check, the ablation runner, `report.md` and JSON, and the CI regression baseline. | everything above |
| `concord.api` | Read-only FastAPI app for the dashboard. The one write is a human review decision, stored as an audit event. | store, audit |
| `web/` | Next.js dashboard: run overview, exception queue, match explorer, audit timeline. | api |

## Data flow and contracts

1. **Ingest** produces immutable canonical records. Every record keeps its source `raw` payload so evidence can quote it.
2. **Pipeline state** is a set of unconsumed records per source. A stage reads from that set and returns proposals; the orchestrator runs each proposal through the gate and, if accepted, consumes its members. Stages never mutate state themselves.
3. **Invariant gate** is a pure function `(proposal, state, config) → Verdict`. It checks:
   - amounts balance exactly (`delta == 0`) or the delta is fully explained by linked records or a categorised `ProposedJournalEntry`;
   - all dates fall within the configured windows;
   - no member is already consumed;
   - sign conventions (refunds and debits reduce).
   The gate is the only path to acceptance for both the deterministic stages and the agent.
4. **Residue** (records left after S3, plus ambiguous S3 cases) is clustered into exceptions and passed to the agent.
5. **Agent policy** auto-resolves only when the gate passes, the evidence is unique, and confidence ≥ threshold. Otherwise `NEEDS_REVIEW` with a diagnosis, or `UNRESOLVED` when the budget runs out. If the LLM is down, the residue is marked `NEEDS_REVIEW (agent unavailable)` and the run still completes.
6. **Audit** receives an event for every stage decision, tool call, LLM prompt hash and response, gate verdict and human action. Replay rebuilds a run from the log alone (its input files are stored as blobs and the model's replies are logged events) and asserts byte equality (ADR-023).

## Determinism

- A run is a function of `(dataset, config, code version)`. The run id is derived from their hashes.
- Every stage iterates records in a stable sort order (by id), never dict or set order that depends on hashing.
- The generator uses one explicitly seeded `random.Random` per run, split into named sub-streams so adding a noise knob doesn't shift unrelated draws.
- LLM responses are cached by prompt hash, so eval reruns make no new calls and give the same output.
- The matcher never reads the wall clock. Time budgets on the agent are recorded as outcomes (`UNRESOLVED: budget`) so a budget hit is visible in replay.

## Safety boundaries

- Concord has no credentials that can move money. Keys other than `rzp_test_` are refused when they are loaded. The reconciliation client (`ReconClient`) exposes only read methods; the seeder that creates test orders, captures and refunds is a separate class that also refuses any other key.
- Agent tools are read-only queries over the run state. The agent can propose; only the gate can accept.
- LLM output is JSON validated by Pydantic. Invalid output gets one retry, then falls back to `NEEDS_REVIEW`.

## Matcher layout (`concord.match`)

| Module | Role |
|---|---|
| `inputs` | `ReconInputs`: deduplicated records from the three sources plus derived settlements; `load_inputs(dir)` |
| `config` | `MatchConfig`: stages to run, date windows, subset-search caps, fee rates, confidence values |
| `loop_a` | orders built from recon rows (union-find), key tiers from order id to edit-distance receipt, uniqueness checks, residue classification (ADR-016) |
| `loop_b` | UTR anchors, one bounded subset search per credit, abstention on ties, residue classification and proposed journal entries for short credits (ADR-017) |
| `orders` | which recon rows form one order; shared by Loop A and the gate |
| `subset` | `find_subsets`: exact bounded subset-sum over paise, behind the `SubsetFinder` protocol |
| `gate` | `check(proposal, inputs, consumed, config)`: the only path to acceptance (ADR-018) |
| `pipeline` | `run_matcher`: runs S1, S2, S3 to a fixed point, gates every proposal, returns a `MatchResult` |

`concord.store.SqliteStore` keeps results; `concord match <dir> [--db] [--json] [--stages]` runs the pipeline from the command line.

## Swappable parts

- **Store:** repository interface; SQLite now, Postgres later.
- **Subset-sum search:** behind an interface so a compiled implementation can replace the Python one if profiling justifies it.
- **LLM provider:** interface with local and hosted implementations, selected by `CONCORD_LLM_PROVIDER`.
