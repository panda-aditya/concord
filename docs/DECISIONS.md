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
