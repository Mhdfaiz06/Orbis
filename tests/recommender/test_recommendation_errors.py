
import pytest
from types import SimpleNamespace
from openai import APIConnectionError
import httpx

from recommender import recommendation


def mock_response(content):
    """Create a fake Gemini response without an API call."""
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content)
            )
        ]
    )


def test_empty_response_is_rejected(monkeypatch):
    monkeypatch.setattr(
        recommendation._client.chat.completions,
        "create",
        lambda **kwargs: mock_response("")
    )

    with pytest.raises(ValueError, match="empty response"):
        recommendation.get_recommendations({}, [])


def test_invalid_json_is_rejected(monkeypatch):
    monkeypatch.setattr(
        recommendation._client.chat.completions,
        "create",
        lambda **kwargs: mock_response("This is not JSON")
    )

    with pytest.raises(ValueError, match="valid JSON"):
        recommendation.get_recommendations({}, [])


def test_missing_recommended_places_is_rejected(monkeypatch):
    monkeypatch.setattr(
        recommendation._client.chat.completions,
        "create",
        lambda **kwargs: mock_response('{"message": "No results"}')
    )

    with pytest.raises(ValueError, match="recommended_places"):
        recommendation.get_recommendations({}, [])


def test_api_connection_error_is_handled(monkeypatch):
    def raise_api_error(**kwargs):
        raise APIConnectionError(
            request=httpx.Request(
                "POST",
                "https://generativelanguage.googleapis.com/"
            )
        )

    monkeypatch.setattr(
        recommendation._client.chat.completions,
        "create",
        raise_api_error
    )

    with pytest.raises(RuntimeError, match="Gemini API request failed"):
        recommendation.get_recommendations({}, [])
