from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fixture_site import FixtureSite  # noqa: E402


@pytest.fixture()
def site():
    fixture = FixtureSite().start()
    try:
        yield fixture
    finally:
        fixture.close()
