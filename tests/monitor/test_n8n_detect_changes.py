"""The "Detect changes" Code node of monitor/n8n/orbis_weather_webhook.json, run as JavaScript in Node with n8n's
helpers ($, $input, $getWorkflowStaticData) replaced by small fakes. Offline: the Open-Meteo answers are made up here."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

FLOW = Path(__file__).resolve().parents[2] / "monitor" / "n8n" / "orbis_weather_webhook.json"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is needed to run the n8n Code node")

RUNNER = """
const { code, places, answers, memory } = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const $ = (name) => {
  if (name !== 'One row per place') throw new Error('unexpected node ' + name);
  return { all: () => places };
};
const $input = { all: () => answers };
const $getWorkflowStaticData = () => memory;
const run = new Function('$', '$input', '$getWorkflowStaticData', code);
process.stdout.write(JSON.stringify({ out: run($, $input, $getWorkflowStaticData), memory }));
"""


def code() -> str:
    flow = json.loads(FLOW.read_text(encoding="utf-8"))
    return next(n for n in flow["nodes"] if n["name"] == "Detect changes")["parameters"]["jsCode"]


def place(trip, name, dates=("2026-12-18",), version=1):
    return {"json": {"itinerary_id": trip, "version": version, "dates": list(dates), "name": name,
                     "lat": 10.0, "lon": 77.0}}


def forecast(day, rainy_hours=(), *, paired=None):
    times = [f"{day}T{h:02d}:00" for h in range(24)]
    item = {"json": {"hourly": {
        "time": times,
        "precipitation_probability": [90 if h in rainy_hours else 5 for h in range(24)],
        "precipitation": [2.0 if h in rainy_hours else 0.0 for h in range(24)],
        "weather_code": [63 if h in rainy_hours else 1 for h in range(24)],
    }}}
    if paired is not None:
        item["pairedItem"] = {"item": paired}
    return item


def failed(paired=None, message="getaddrinfo ENOTFOUND api.open-meteo.com"):
    item = {"json": {"error": {"message": message}}}
    if paired is not None:
        item["pairedItem"] = {"item": paired}
    return item


def run(places, answers, memory=None):
    payload = {"code": code(), "places": places, "answers": answers, "memory": memory or {}}
    done = subprocess.run([NODE, "-e", RUNNER], input=json.dumps(payload), capture_output=True, text=True, timeout=30,
                          check=False)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    [reply] = result["out"]
    return reply["json"], result["memory"]


def rain_by_trip(reply):
    return {r["trip_id"]: r["environmental_data"]["weather"]["rain"] for r in reply["results"]}


def test_rain_hours_become_windows_per_trip_day():
    reply, _ = run([place("t1", "Tea Museum")], [forecast("2026-12-18", (10, 11, 12, 15), paired=0)])
    assert rain_by_trip(reply) == {"t1": {"2026-12-18": [["10:00", "13:00"], ["15:00", "16:00"]]}}


def test_a_failed_forecast_in_the_middle_is_skipped_and_the_others_stay_paired():
    places = [place("t1", "Tea Museum"), place("t2", "Echo Point"), place("t3", "Mattupetty Dam")]
    # answers arrive with the failed one in the middle; each carries the place it was asked for
    answers = [forecast("2026-12-18", (9,), paired=0), failed(paired=1), forecast("2026-12-18", (14, 15), paired=2)]

    reply, _ = run(places, answers)

    assert rain_by_trip(reply) == {"t1": {"2026-12-18": [["09:00", "10:00"]]},
                                   "t3": {"2026-12-18": [["14:00", "16:00"]]}}
    assert reply["skipped"] == [{"trip_id": "t2", "place": "Echo Point", "reason": "forecast failed"}]


def test_pairing_follows_paired_item_not_the_answer_order():
    places = [place("t1", "Tea Museum"), place("t2", "Echo Point")]
    answers = [forecast("2026-12-18", (), paired=1), forecast("2026-12-18", (16,), paired=0)]

    reply, _ = run(places, answers)

    assert rain_by_trip(reply) == {"t1": {"2026-12-18": [["16:00", "17:00"]]}, "t2": {"2026-12-18": []}}


def test_without_paired_item_the_index_is_used():
    reply, _ = run([place("t1", "Tea Museum")], [forecast("2026-12-18", (8,))])
    assert rain_by_trip(reply) == {"t1": {"2026-12-18": [["08:00", "09:00"]]}}


def test_a_trip_whose_every_forecast_failed_or_was_empty_is_not_reported_at_all():
    places = [place("t1", "Tea Museum"), place("t1", "Echo Point")]
    answers = [failed(paired=0), {"json": {"hourly": {"time": []}}, "pairedItem": {"item": 1}}]

    reply, _ = run(places, answers)

    assert reply["results"] == []  # never "dry" (that would clear rain) and never rain from nothing
    assert [s["reason"] for s in reply["skipped"]] == ["forecast failed", "no hourly data"]


def test_a_day_no_place_answered_for_is_left_out():
    places = [place("t1", "Tea Museum", dates=("2026-12-18", "2026-12-19"))]
    reply, _ = run(places, [forecast("2026-12-18", (), paired=0)])  # the answer covers the first day only
    assert rain_by_trip(reply) == {"t1": {"2026-12-18": []}}


def test_stateless_every_run_returns_the_current_windows_and_keeps_no_memory():
    places = [place("t1", "Tea Museum")]
    answers = [forecast("2026-12-18", (10,), paired=0)]

    first, memory = run(places, answers)
    second, memory_after = run(places, answers, memory)

    assert first == second and rain_by_trip(second) == {"t1": {"2026-12-18": [["10:00", "11:00"]]}}
    assert memory_after == {}  # nothing recorded: a failed apply in the backend is simply sent again next run
