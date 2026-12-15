import asyncio
from types import SimpleNamespace

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError

from backend.app.schemas import PlanRequest
from mcp_server import server

EXPECTED_TOOLS = {
    "parse_trip_request",
    "plan_trip",
    "get_itinerary",
    "list_proposals",
    "decide_proposal",
    "report_delay",
    "discover_places",
    "import_place",
}


def sample_itinerary(itinerary_id="itn_1", version=2):
    return {
        "itinerary_id": itinerary_id,
        "region": "munnar",
        "version": version,
        "days": [
            {
                "day": 1,
                "date": "2026-12-19",
                "visits": [
                    {
                        "poi_id": "munnar_002",
                        "name": "KDHP Tea Museum",
                        "arrival": "09:30",
                        "departure": "10:45",
                        "outdoor": False,
                    },
                    {
                        "poi_id": "munnar_001",
                        "name": "Mattupetty Dam",
                        "arrival": "11:15",
                        "departure": "12:15",
                        "outdoor": True,
                    },
                ],
                "route": {"geometry": {"type": "LineString", "coordinates": [[77.0, 10.0]]}, "legs": []},
            }
        ],
    }


def test_all_six_tools_are_registered():
    tools = asyncio.run(server.mcp.list_tools())
    assert {t.name for t in tools} == EXPECTED_TOOLS


def test_summary_strips_geometry_and_keeps_schedule():
    out = server._summary(sample_itinerary())
    assert out == {
        "itinerary_id": "itn_1",
        "version": 2,
        "days": [
            {
                "day": 1,
                "date": "2026-12-19",
                "stops": [
                    {
                        "poi_id": "munnar_002",
                        "name": "KDHP Tea Museum",
                        "arrive": "09:30",
                        "leave": "10:45",
                        "outdoor": False,
                    },
                    {
                        "poi_id": "munnar_001",
                        "name": "Mattupetty Dam",
                        "arrive": "11:15",
                        "leave": "12:15",
                        "outdoor": True,
                    },
                ],
            }
        ],
    }


def test_parse_trip_request_calls_nl_parse(monkeypatch):
    calls = []

    def fake_call(method, path, **kw):
        calls.append((method, path, kw))
        return {"preferences": {"destination": "Munnar", "number_of_days": 2}, "missing": [], "assumptions": []}

    monkeypatch.setattr(server, "_call", fake_call)
    res = server.parse_trip_request("two days in munnar")

    assert calls == [("POST", "/api/nl/parse", {"json": {"text": "two days in munnar"}})]
    assert res["preferences"]["destination"] == "Munnar"


def test_plan_trip_calls_api_plan_and_returns_summary(monkeypatch):
    calls = []

    def fake_call(method, path, **kw):
        calls.append((method, path, kw))
        return {"itinerary": sample_itinerary()}

    monkeypatch.setattr(server, "_call", fake_call)
    prefs = {
        "destination": "Munnar",
        "start_date": "2026-12-15",
        "number_of_days": 2,
        "budget": 6000,
        "currency": "USD",
        "daily_start_time": "08:30",
        "daily_end_time": "17:30",
        "travel_mode": "walking",
        "interests": ["tea"],
        "preferred_categories": ["museum"],
        "must_visit": ["Tea Museum"],
        "group_size": 4,
        "accessibility_required": True,
        "weather_condition": "rain",
    }
    res = server.plan_trip(prefs)

    assert calls == [("POST", "/api/plan", {"json": {"preferences": prefs, "region": "munnar"}})]
    PlanRequest.model_validate(calls[0][2]["json"])
    assert res["itinerary_id"] == "itn_1"
    assert len(res["days"][0]["stops"]) == 2


def test_plan_trip_populates_safe_defaults_and_preserves_caller_values(monkeypatch):
    calls = []

    def fake_call(method, path, **kw):
        calls.append((method, path, kw))
        return {"itinerary": sample_itinerary()}

    monkeypatch.setattr(server, "_call", fake_call)
    prefs = {
        "destination": "Munnar",
        "start_date": "2026-12-15",
        "number_of_days": 3,
        "budget": 10000,
        "interests": ["tea", "nature"],
        "group_size": 4,
    }
    server.plan_trip(prefs)

    sent = calls[0][2]["json"]
    validated = PlanRequest.model_validate(sent)
    assert validated.region == "munnar"
    assert sent["preferences"] == {
        "destination": "Munnar",
        "start_date": "2026-12-15",
        "number_of_days": 3,
        "budget": 10000,
        "currency": "INR",
        "daily_start_time": "09:00",
        "daily_end_time": "18:00",
        "travel_mode": "driving",
        "interests": ["tea", "nature"],
        "preferred_categories": [],
        "must_visit": [],
        "group_size": 4,
        "accessibility_required": False,
        "weather_condition": "clear",
    }


def test_plan_trip_sanitizes_region_without_mutating_destination(monkeypatch):
    calls = []

    def fake_call(method, path, **kw):
        calls.append((method, path, kw))
        return {"itinerary": sample_itinerary()}

    monkeypatch.setattr(server, "_call", fake_call)
    server.plan_trip(
        {
            "destination": "Munnar, Kerala",
            "start_date": "2026-12-15",
            "number_of_days": 2,
            "budget": 5000,
        }
    )
    first_payload = calls[0][2]["json"]
    PlanRequest.model_validate(first_payload)
    assert first_payload["region"] == "munnar"
    assert first_payload["preferences"]["destination"] == "Munnar, Kerala"

    server.plan_trip(
        {
            "destination": "Munnar-Hill! Station",
            "start_date": "2026-12-15",
            "number_of_days": 2,
            "budget": 5000,
        }
    )
    second_payload = calls[1][2]["json"]
    PlanRequest.model_validate(second_payload)
    assert second_payload["region"] == "munnar_hill_station"
    assert second_payload["preferences"]["destination"] == "Munnar-Hill! Station"


def test_plan_trip_raises_clear_error_when_core_fields_missing(monkeypatch):
    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("_call should not run when required core fields are missing")

    monkeypatch.setattr(server, "_call", fail_if_called)

    with pytest.raises(ToolError, match=r"start_date.*budget"):
        server.plan_trip({"destination": "Munnar", "number_of_days": 2})

    with pytest.raises(ToolError, match=r"destination"):
        server.plan_trip({"destination": "   ", "start_date": "2026-12-15", "number_of_days": 2, "budget": 5000})


def test_get_itinerary_calls_endpoint_and_returns_summary(monkeypatch):
    calls = []

    def fake_call(method, path, **kw):
        calls.append((method, path, kw))
        return sample_itinerary("itn_42", version=3)

    monkeypatch.setattr(server, "_call", fake_call)
    res = server.get_itinerary("itn_42")

    assert calls == [("GET", "/api/itineraries/itn_42", {})]
    assert res["itinerary_id"] == "itn_42"
    assert res["version"] == 3


def test_list_proposals_filters_pending_and_shapes_fields(monkeypatch):
    calls = []

    def fake_call(method, path, **kw):
        calls.append((method, path, kw))
        return [
            {
                "id": "prop_1",
                "source": "monitor_rain",
                "severity": "high",
                "reason": "Heavy rain forecast",
                "explanation": "Swap outdoor stop for Tea Museum.",
                "base_version": 2,
                "preview_itinerary": sample_itinerary(),
            }
        ]

    monkeypatch.setattr(server, "_call", fake_call)
    res = server.list_proposals("itn_1")

    assert calls == [("GET", "/api/proposals", {"params": {"itinerary_id": "itn_1", "status": "pending"}})]
    assert res == {
        "proposals": [
            {
                "id": "prop_1",
                "source": "monitor_rain",
                "severity": "high",
                "reason": "Heavy rain forecast",
                "explanation": "Swap outdoor stop for Tea Museum.",
                "base_version": 2,
            }
        ]
    }


def test_list_proposals_returns_empty_wrapper_when_none_pending(monkeypatch):
    calls = []

    def fake_call(method, path, **kw):
        calls.append((method, path, kw))
        return []

    monkeypatch.setattr(server, "_call", fake_call)
    res = server.list_proposals("itn_1")

    assert calls == [("GET", "/api/proposals", {"params": {"itinerary_id": "itn_1", "status": "pending"}})]
    assert res == {"proposals": []}


def test_decide_proposal_accept_and_decline(monkeypatch):
    calls = []

    def fake_call(method, path, **kw):
        calls.append((method, path, kw))
        if path.endswith("/accept"):
            return sample_itinerary("itn_1", version=3)
        return {"id": "prop_1", "status": "declined"}

    monkeypatch.setattr(server, "_call", fake_call)

    accepted = server.decide_proposal("prop_1", base_version=2, accept=True)
    declined = server.decide_proposal("prop_1", base_version=2, accept=False, note="Keep original plan")

    assert calls == [
        ("POST", "/api/proposals/prop_1/accept", {"json": {"base_version": 2}}),
        ("POST", "/api/proposals/prop_1/decline", {"json": {"note": "Keep original plan"}}),
    ]
    assert accepted["version"] == 3
    assert declined["status"] == "declined"


def test_report_delay_always_sets_commit_false(monkeypatch):
    calls = []

    def fake_call(method, path, **kw):
        calls.append((method, path, kw))
        return {"status": "proposal", "proposal": {"id": "prop_delay_1"}}

    monkeypatch.setattr(server, "_call", fake_call)
    res = server.report_delay("itn_1", day=1, minutes=30, from_time="11:00")

    assert calls == [
        (
            "POST",
            "/api/itineraries/itn_1/delay",
            {"json": {"day": 1, "minutes": 30, "from_time": "11:00", "commit": False}},
        )
    ]
    assert res["status"] == "proposal"


def test_call_raises_clear_error_when_api_unreachable(monkeypatch):
    def fail_request(*_args, **_kwargs):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(server.httpx, "request", fail_request)

    with pytest.raises(
        ToolError,
        match=r"ORBiS API is unreachable at .*\. Please check whether the backend is running\.",
    ):
        server._call("GET", "/api/health")


def test_call_raises_clear_error_on_http_error_status(monkeypatch):
    def error_response(*_args, **_kwargs):
        return SimpleNamespace(status_code=404, text="Not Found", content=b"Not Found")

    monkeypatch.setattr(server.httpx, "request", error_response)

    with pytest.raises(ToolError, match=r"Orbis API POST /api/nl/parse -> 404: Not Found"):
        server._call("POST", "/api/nl/parse", json={"text": "hi"})


def test_get_itinerary_via_mcp_surfaces_unreachable_message(monkeypatch):
    def fail_request(*_args, **_kwargs):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(server.httpx, "request", fail_request)

    with pytest.raises(ToolError) as exc_info:
        asyncio.run(server.mcp.call_tool("get_itinerary", {"itinerary_id": "itn_1"}))

    assert not isinstance(exc_info.value, UnexpectedToolError)
    message = str(exc_info.value)
    assert "ORBiS API is unreachable at" in message
    assert "Please check whether the backend is running." in message


def test_discover_places_calls_http_endpoint(monkeypatch):
    calls = []

    def fake_call(method, path, **kw):
        calls.append((method, path, kw))
        return [{"poi": {"poi_id": "munnar_012", "name": "Eravikulam National Park"}}]

    monkeypatch.setattr(server, "_call", fake_call)
    res = server.discover_places(region="munnar", month=12, interests=["tea", "waterfalls"], itinerary_id="itn_1")

    assert calls == [
        (
            "GET",
            "/api/discover",
            {"params": {"region": "munnar", "month": 12, "interests": "tea,waterfalls", "itinerary_id": "itn_1"}},
        )
    ]
    assert res[0]["poi"]["poi_id"] == "munnar_012"


def test_import_place_calls_http_endpoint_and_requires_confirmation_in_description(monkeypatch):
    calls = []

    def fake_call(method, path, **kw):
        calls.append((method, path, kw))
        return {"poi": {"poi_key": "gp:ChIJ_1"}, "confidence": "provisional", "defaulted": ["entry_cost"]}

    monkeypatch.setattr(server, "_call", fake_call)
    res = server.import_place(google_place_id="ChIJ_1", region="munnar")

    assert calls == [
        ("POST", "/api/places/import", {"json": {"google_place_id": "ChIJ_1", "region": "munnar"}})
    ]
    assert res["confidence"] == "provisional"

    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    desc = (tools["import_place"].description or "").lower()
    assert "confirmation" in desc


def test_mcp_server_remains_http_only_without_backend_or_recommender_imports():
    from pathlib import Path

    source = Path(server.__file__).read_text(encoding="utf-8")
    assert "from backend" not in source
    assert "import backend" not in source
    assert "from recommender" not in source
    assert "import recommender" not in source
