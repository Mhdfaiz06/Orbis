from types import SimpleNamespace

import pytest

from recommender import recommendation


def _no_live_call(**kwargs):
    raise AssertionError("A test tried to call the live Gemini API.")


@pytest.fixture(autouse=True)
def offline_llm_client(monkeypatch):
    """Install a fake client so no test can reach Gemini or need a key."""
    fake = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=_no_live_call)
        )
    )
    monkeypatch.setattr(recommendation, "_client", fake)
    return fake
