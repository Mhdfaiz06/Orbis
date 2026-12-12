"""Repo-wide test guard (every test directory: tests/, evaluation/, ...): no test may reach Google Places, the place
pipeline's Gemini tagging or Wikidata, whatever the developer's .env holds.

Set before anything imports the backend: backend/app/config.py loads .env with load_dotenv(), which never overrides a
variable that is already set, so these empty values win. Spec 11 rule: "No network in tests: inject fakes."
"""

import os
import tempfile

import pytest

_LEDGER_DIR = tempfile.mkdtemp(prefix="orbis-test-ledger-")
GUARD = {
    "GOOGLE_PLACES_API_KEY": "",
    "PLACES_LLM": "off",
    "PLACES_WIKIDATA": "off",
    "PLACES_LEDGER_PATH": os.path.join(_LEDGER_DIR, "places_ledger.sqlite3"),
    "PLACES_DB_PATH": os.path.join(_LEDGER_DIR, "places.sqlite3"),
}
os.environ.update(GUARD)


@pytest.fixture(autouse=True)
def no_live_place_services(monkeypatch, tmp_path):
    """Again per test, in case an earlier test changed the environment; each test gets its own place database and
    ledger, so a cached place never carries over from one test to the next."""
    for name, value in GUARD.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PLACES_LEDGER_PATH", str(tmp_path / "places_ledger.sqlite3"))
    monkeypatch.setenv("PLACES_DB_PATH", str(tmp_path / "places.sqlite3"))
