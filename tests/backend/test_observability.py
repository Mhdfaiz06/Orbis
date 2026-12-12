import logging

import pytest

from backend.app import observability
from backend.app.observability import get_trace_store, span, trace, truncate

from .conftest import make_preferences, plan

PLAN_STAGES = [
    "request.received",
    "fetch.pois",
    "recommend.shortlist",
    "recommend.llm",
    "recommend.validate",
    "adapter",
    "routing.matrix",
    "schedule.phase1",
    "schedule.alns",
    "schedule.local_search",
    "routing.route",
    "routing.route",
    "validate.itinerary",
    "store.save",
    "response",
    "http.request",  # the request's root span (TraceMiddleware), recorded when the response is done
]


def test_plan_emits_every_stage_in_order(client):
    body = plan(client)
    spans = client.get("/api/traces", params={"trace_id": body["trace_id"]}).json()

    assert [s["stage"] for s in spans] == PLAN_STAGES
    assert all(s["status"] == "ok" for s in spans)
    assert all(s["duration_ms"] >= 0 for s in spans)
    fields = {"trace_id", "span_id", "parent_id", "stage", "component", "status",
              "started_at", "duration_ms", "input", "output", "meta"}
    assert all(set(s) == fields for s in spans)


def test_replan_emits_replan_stages(client):
    itinerary = plan(client, number_of_days=1)["itinerary"]
    result = client.post(
        "/api/simulate/rain", json={"itinerary_id": itinerary["itinerary_id"], "start": "12:00", "end": "17:00"}
    ).json()
    stages = [s["stage"] for s in client.get("/api/traces", params={"trace_id": result["trace_id"]}).json()]

    assert stages == ["request.received", "agent.impact", "replan.alns", "validate.itinerary", "routing.route", "notify",
                      "http.request"]


def test_span_records_errors_and_reraises():
    get_trace_store().clear()

    with trace("t-err"):
        with pytest.raises(KeyError):
            with span("adapter"):
                raise KeyError("boom")

    [record] = get_trace_store().list(trace_id="t-err")
    assert record["status"] == "error"
    assert "KeyError" in record["meta"]["error"]


def test_nested_spans_get_parent_ids():
    get_trace_store().clear()

    with trace("t-nest"):
        with span("outer") as outer:
            with span("inner"):
                pass

    inner, outer_record = get_trace_store().list(trace_id="t-nest")
    assert inner["parent_id"] == outer.span_id
    assert outer_record["parent_id"] is None


def test_payloads_are_truncated_and_redacted():
    big = truncate({"text": "x" * 5000})
    assert big["_truncated"] is True and len(big["preview"]) == 2048

    redacted = truncate({"api_key": "secret-value", "nested": {"Authorization": "Bearer abc"}, "ok": 1})
    assert redacted == {"api_key": "***", "nested": {"Authorization": "***"}, "ok": 1}


def test_trace_store_failure_does_not_break_the_request(client, monkeypatch, caplog):
    def broken_add(record):
        raise RuntimeError("store down")

    monkeypatch.setattr(get_trace_store(), "add", broken_add)

    with caplog.at_level(logging.ERROR, logger=observability.__name__):
        body = plan(client)

    assert body["itinerary"]["days"]
    assert any("Failed to record trace span" in r.message for r in caplog.records)


def test_post_trace_and_websocket_stream(client):
    span_body = {
        "trace_id": "ext-1",
        "span_id": "s1",
        "parent_id": None,
        "stage": "monitor.poll",
        "component": "n8n",
        "status": "ok",
        "started_at": "2026-10-20T10:00:00+00:00",
        "duration_ms": 12.5,
        "input": {},
        "output": {"events": 0},
        "meta": {},
    }

    with client.websocket_connect("/ws/traces") as ws:
        response = client.post("/trace", json=span_body)
        received = ws.receive_json()

    assert response.status_code == 202
    assert received["stage"] == "monitor.poll"
    assert client.get("/api/traces", params={"trace_id": "ext-1"}).json()[0]["span_id"] == "s1"


def test_post_trace_validates_status(client):
    response = client.post("/trace", json={"trace_id": "x", "span_id": "y", "stage": "s", "component": "c",
                                           "status": "maybe", "started_at": "now", "duration_ms": 1})
    assert response.status_code == 422


# HTTP request spans (TraceMiddleware) and the providers list

def test_every_api_call_is_one_trace_rooted_at_its_request(client):
    response = client.post("/api/plan", json={"preferences": make_preferences(), "region": "munnar"})
    trace_id = response.headers["x-trace-id"]
    spans = client.get("/api/traces", params={"trace_id": trace_id}).json()
    root = next(s for s in spans if s["stage"] == "http.request")

    assert response.json()["trace_id"] == trace_id
    assert root["parent_id"] is None and root["component"] == "http"
    assert root["input"] == {"method": "POST", "path": "/api/plan", "query": ""}
    assert root["output"] == {"status": 200}
    top = [s for s in spans if s["parent_id"] == root["span_id"]]
    assert "request.received" in [s["stage"] for s in top]
    assert all(s["trace_id"] == trace_id for s in spans)


def test_reads_are_traced_but_trace_endpoints_are_not(client):
    get_trace_store().clear()
    pois = client.get("/api/pois", params={"region": "munnar"})
    client.get("/api/traces")
    client.get("/api/traces")

    spans = client.get("/api/traces").json()

    assert [(s["stage"], s["input"]["path"], s["input"]["query"]) for s in spans] == [
        ("http.request", "/api/pois", "region=munnar")]
    assert pois.headers["x-trace-id"] == spans[0]["trace_id"]


def test_failed_requests_are_marked(client):
    get_trace_store().clear()
    client.get("/api/itineraries/missing")
    client.get("/api/pois", params={"region": "nowhere"})

    rows = {s["input"]["path"]: s for s in client.get("/api/traces").json()}

    assert rows["/api/itineraries/missing"]["output"] == {"status": 404}
    assert rows["/api/itineraries/missing"]["status"] == "ok"  # a 4xx is the client's problem, not a broken span
    assert rows["/api/pois"]["output"] == {"status": 503} and rows["/api/pois"]["status"] == "error"


def test_trace_joins_an_outer_trace():
    with trace() as outer:
        with trace() as inner:
            assert inner == outer

    with trace("given") as given:
        assert given == "given"


def test_providers_describe_the_pipeline_without_secrets(client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "sk-very-secret-value")
    monkeypatch.setenv("MONITOR_TOKEN", "tok-very-secret-value")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:pw-very-secret@db/x")
    monkeypatch.setenv("TOMTOM_API_KEY", "tt-very-secret-value")

    body = client.get("/api/providers").json()
    text = str(body)

    assert body["switching"] == "restart"
    ids = [p["id"] for p in body["providers"]]
    # "traffic" added in place-details-v1 (live traffic: TRAFFIC_PROVIDER, daily cap, degraded)
    # "google_places" added in places-budget-v1 (monthly budget per tier, paused, no key)
    assert ids == ["ranking", "routing", "weather", "store", "monitor", "places", "google_places", "scheduler", "traffic"]
    ranking = body["providers"][0]
    assert ranking["mode"] == {"env": "RECOMMENDER_MODE", "current": "canned", "options": ["live", "canned"]}
    assert ranking["details"]["api_key"] == "configured" and "recommend.llm" in ranking["stages"]
    assert next(p for p in body["providers"] if p["id"] == "places")["details"]["places"] > 0
    assert "very-secret" not in text and "pw-very" not in text


def test_live_ranking_without_a_key_is_a_warning(client, monkeypatch):
    monkeypatch.setenv("RECOMMENDER_MODE", "live")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    ranking = client.get("/api/providers").json()["providers"][0]

    assert ranking["status"] == "warning" and "GEMINI_API_KEY is not set" in ranking["note"]
