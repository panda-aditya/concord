from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def phase1_dir() -> Path:
    return FIXTURES / "phase1"
