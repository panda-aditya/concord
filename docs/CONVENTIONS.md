# Conventions

How work on Concord is done. `docs/PLAN.md` is the source of truth for scope, architecture and phases; this file is the short version of the rules plus the repo conventions.

## Working rules

1. **Document before code.** A phase starts from the docs. A design change updates the docs in the same PR.
2. **One phase at a time.** Each phase has acceptance criteria in `docs/PLAN.md` §13. A phase is done when its criteria pass and CI is green. Each phase ends with a summary: what changed, what's left, decisions logged.
3. **Determinism is a feature.** Every run is reproducible from `(seed, config, code version)`. No hidden randomness, no wall-clock-dependent logic in the matcher. Randomness comes from an explicitly seeded `random.Random`, never the global one.
4. **Money is integers.** All amounts are paise as `int`. No `float` for money anywhere: not in models, tests, the API or the dashboard. Rupee formatting happens only at the display edge.
5. **Concord never moves money.** It reads data and proposes matches and journal entries. No write access to any payment API. This is a design constraint, not a TODO.
6. **The LLM proposes, arithmetic decides.** No match is accepted on LLM say-so. Every accepted match passes the deterministic invariant gate.
7. **Honest metrics.** Reports show failures and unresolved exceptions, not only headline numbers.
8. **Log non-obvious choices** in `docs/DECISIONS.md` (context → decision → alternatives → consequences). Entries are append-only once merged; a reversal is a new entry that supersedes the old one.

## Repo layout

See `docs/PLAN.md` §4. In short: Python package `concord/` (one subpackage per pipeline stage), `tests/` (`unit`, `property`, `golden`, `integration`, `fixtures`), `scripts/` (thin CLIs over the package), `web/` (Next.js dashboard), `docs/`.

## Python

- Python 3.12, managed with `uv`. `uv sync` installs everything; `uv.lock` is committed and CI installs with `--locked`.
- Lint and format: `uv run ruff check .` and `uv run ruff format .` (line length 100).
- Types: `uv run pyright`. The `concord/` package is checked in strict mode; tests and scripts in standard mode.
- Tests: `uv run pytest`. Slow tests carry `@pytest.mark.slow` and are left out of the default CI run.
- Models are Pydantic v2, frozen where practical. Use `StrictInt` (or a validator) for paise fields so a float is rejected, never coerced.
- Timestamps are timezone-aware UTC `datetime`. A naive datetime is a bug.
- IDs are `str` and keep their source prefix (`pay_`, `rfnd_`, `setl_`, `order_`).
- No `print` in library code; the CLI and scripts may print.
- Library code doesn't read the environment or the clock directly. Configuration comes in as arguments.

## Web

- Next.js (App Router) + TypeScript + Tailwind in `web/`. `npm ci`, `npm run lint`, `npm run build`.
- The dashboard is read-only. Its only writes are human review decisions, which become audit events (no money moves).
- Amounts arrive from the API as integer paise and are formatted for display in one helper.

## Git and CI

- Changes reach `main` only through PRs: each phase (or reviewable step) lands as its own branch and PR. Branches are named `phase-N/<topic>`. When the owner is away, PRs stack on each other.
- CI (`.github/workflows/ci.yml`) runs ruff, pyright and pytest for Python, and lint and build for the web app. From Phase 4 it also runs a small eval and fails if precision or match rate drops by more than 1 percentage point.
- Never commit secrets. Keys live in `.env` (gitignored); `.env.example` lists the variables.
- Generated datasets go in `data/` (gitignored). Small fixtures that tests depend on go in `tests/fixtures/`.

## Data and outputs

- Datasets are fully defined by `(preset, seed, N)` and regenerated on demand.
- Reports go to `reports/<run_id>/` (gitignored) as `report.md` plus JSON.
