import logging

import pytest

from backend.app import observability
from backend.app.observability import get_trace_store, span, trace, truncate

from .conftest import plan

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

    assert stages == ["request.received", "agent.impact", "replan.alns", "validate.itinerary", "routing.route", "notify"]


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
