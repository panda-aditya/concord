"""The dashboard's HTTP API, over one results store.

Everything is read-only except recording a review decision, which appends an audit event and
nothing else: Concord never moves money. Amounts are paise as integers and rates are basis points
as integers, so the API never sends a float.

Start it with `concord serve --db <store>`; it listens on 127.0.0.1 only. It has no sign-in, so a
reviewer's name is whatever the request says: fine for a local demo, not for a shared server.
"""

import os
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from concord import __version__
from concord.api import views
from concord.audit import record_review, verify_run
from concord.models import RecordKind
from concord.store import SqliteStore

DB_ENV = "CONCORD_DB"
DEFAULT_DB = Path(".concord/runs.db")
RUN_ID = r"^run_[0-9a-f]{16}$"


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["accept", "reject"]
    reviewer: str = Field(min_length=1, max_length=80)
    note: str = Field(default="", max_length=2000)


class ReviewResponse(BaseModel):
    exception_id: str
    review: views.ReviewView | None


class VerifyResponse(BaseModel):
    run_id: str
    ok: bool
    events: int
    problems: tuple[str, ...]


RunId = Annotated[str, Field(pattern=RUN_ID)]


def create_app(db: Path | str) -> FastAPI:
    store_path = Path(db)
    app = FastAPI(title="Concord", version=__version__)

    def run(run_id: str) -> views.LoadedRun:
        try:
            return views.load_run(store_path, run_id)
        except views.NotFoundError as exc:
            raise HTTPException(404, str(exc)) from None

    def store(*, write: bool = False) -> SqliteStore:
        try:
            return views.open_store(store_path, write=write)
        except views.NotFoundError as exc:
            raise HTTPException(404, str(exc)) from None

    @app.get("/health")
    def health() -> dict[str, str]:
        """Liveness check used by the dashboard and CI."""
        return {"status": "ok", "version": __version__}

    @app.get("/runs")
    def runs() -> list[views.RunSummary]:
        try:
            return views.list_runs(store_path)
        except views.NotFoundError:
            return []

    @app.get("/runs/{run_id}")
    def overview(run_id: RunId) -> views.RunOverview:
        return views.overview(run(run_id), store())

    @app.get("/runs/{run_id}/exceptions")
    def exceptions(run_id: RunId) -> list[views.ExceptionView]:
        loaded = run(run_id)
        return views.exception_queue(loaded, store().events(run_id))

    @app.post("/runs/{run_id}/exceptions/{exception_id}/review")
    def review(run_id: RunId, exception_id: str, body: ReviewRequest) -> ReviewResponse:
        run(run_id)
        s = store(write=True)
        try:
            record_review(s, run_id, exception_id, body.decision, body.reviewer, body.note)
        except KeyError as exc:
            raise HTTPException(404, str(exc).strip("'\"")) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        latest = views.latest_reviews(s.events(run_id)).get(exception_id)
        return ReviewResponse(exception_id=exception_id, review=latest)

    @app.get("/runs/{run_id}/records")
    def records(
        run_id: RunId,
        q: Annotated[str, Query(max_length=100)] = "",
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> list[views.RecordView]:
        return views.search_records(run(run_id), q, limit)

    @app.get("/runs/{run_id}/record")
    def record(
        run_id: RunId,
        kind: RecordKind,
        record_id: Annotated[str, Query(alias="id", min_length=1, max_length=200)],
    ) -> views.RecordDetail:
        """One record. Its id is a query parameter, not a path segment: ledger ids can hold
        slashes (INV/2026/17) or be `..`, which a path would split or normalise away."""
        try:
            return views.record_detail(run(run_id), store(), kind, record_id)
        except views.NotFoundError as exc:
            raise HTTPException(404, str(exc)) from None

    @app.get("/runs/{run_id}/audit")
    def audit(
        run_id: RunId,
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=500)] = 200,
    ) -> views.AuditPage:
        try:
            return views.audit_page(store(), run_id, offset, limit)
        except views.NotFoundError as exc:
            raise HTTPException(404, str(exc)) from None

    @app.get("/runs/{run_id}/verify")
    def verify(run_id: RunId) -> VerifyResponse:
        """Check the run's hash chain and log; reads only. A run whose log or stored result is
        damaged is reported here (ok false), not refused: that's what this is for."""
        s = store()
        if run_id not in dict(s.list_runs()) and run_id not in s.audited_runs():
            raise HTTPException(404, f"no run {run_id}")
        report = verify_run(s, run_id)
        return VerifyResponse(
            run_id=report.run_id, ok=report.ok, events=report.events, problems=report.problems
        )

    return app


app = create_app(os.environ.get(DB_ENV, str(DEFAULT_DB)))
"""For `uvicorn concord.api.app:app`; `concord serve` is the usual way in."""
