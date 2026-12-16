from fastapi.testclient import TestClient

from concord import __version__
from concord.api.app import app
from concord.cli import main


def test_health_endpoint() -> None:
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_cli_runs() -> None:
    assert main([]) == 0
