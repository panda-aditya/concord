"""FastAPI application. Read-only; endpoints are added as later phases land."""

from fastapi import FastAPI

from concord import __version__

app = FastAPI(title="Concord", version=__version__)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check used by the dashboard and CI."""
    return {"status": "ok", "version": __version__}
