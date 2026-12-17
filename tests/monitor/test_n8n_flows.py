"""The n8n workflow files are importable shapes: names, connections, reachability, no secrets in the JSON."""

import json
import re
from pathlib import Path

import pytest

N8N = Path(__file__).resolve().parents[2] / "monitor" / "n8n"
FLOWS = sorted(N8N.glob("*.json"))
TRIGGERS = ("n8n-nodes-base.scheduleTrigger", "n8n-nodes-base.manualTrigger", "n8n-nodes-base.webhook")


def load(name):
    return json.loads((N8N / name).read_text(encoding="utf-8"))


def node(flow, name):
    return next(n for n in flow["nodes"] if n["name"] == name)


@pytest.mark.parametrize("path", FLOWS, ids=lambda p: p.name)
def test_flow_structure(path):
    flow = json.loads(path.read_text(encoding="utf-8"))
    names = [n["name"] for n in flow["nodes"]]
    assert len(names) == len(set(names)) and flow["settings"]["timezone"] == "Asia/Kolkata"
    assert flow["active"] is False  # imported switched off; activated by hand

    edges = {src: [t["node"] for branch in out["main"] for t in branch] for src, out in flow["connections"].items()}
    assert set(edges) <= set(names) and {t for ts in edges.values() for t in ts} <= set(names)

    reached = [n["name"] for n in flow["nodes"] if n["type"] in TRIGGERS]
    assert reached, "a flow needs a trigger"
    for name in reached:
        reached += [t for t in edges.get(name, []) if t not in reached]
    assert sorted(reached) == sorted(names), "every node is reachable from a trigger"


@pytest.mark.parametrize("path", FLOWS, ids=lambda p: p.name)
def test_no_secrets_in_the_json(path):
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"\d{8,10}:[A-Za-z0-9_-]{30,}", text)  # a Telegram bot token
    for n in json.loads(text)["nodes"]:
        if n["type"] == "n8n-nodes-base.telegram":
            assert n["parameters"]["chatId"] == "={{ $env.TELEGRAM_CHAT_ID }}"
            assert n["credentials"]["telegramApi"] == {"id": "", "name": "Orbis Telegram bot"}
        for h in n["parameters"].get("headerParameters", {}).get("parameters", []):
            assert h["value"].startswith("={{ $env.")


def test_learning_nightly_runs_at_0230_ist_with_the_token():
    flow = load("orbis_learning_nightly.json")
    rule = node(flow, "Every night at 02:30")["parameters"]["rule"]["interval"]
    assert rule == [{"field": "cronExpression", "expression": "30 2 * * *"}]
    run = node(flow, "Run learning job")["parameters"]
    assert run["method"] == "POST" and run["url"].endswith("/api/learning/run")
    assert "http://host.docker.internal:8000" in run["url"]
    assert run["headerParameters"]["parameters"] == [{"name": "X-Monitor-Token", "value": "={{ $env.MONITOR_TOKEN }}"}]


def test_watchdog_alerts_when_the_loop_is_not_running():
    flow = load("orbis_monitor_watchdog.json")
    assert node(flow, "Every 5 minutes")["parameters"]["rule"]["interval"] == [{"field": "minutes", "minutesInterval": 5}]
    status = node(flow, "Monitor status")
    assert status["parameters"]["method"] == "GET" and status["parameters"]["url"].endswith("/api/monitor/status")
    assert "http://host.docker.internal:8000" in status["parameters"]["url"]
    assert status["onError"] == "continueRegularOutput"  # a backend that does not answer is alerted, not ignored
    check = node(flow, "Loop not running?")["parameters"]["conditions"]["conditions"][0]
    assert check["leftValue"] == "={{ $json.running === true }}" and check["operator"]["operation"] == "false"
    # only the true branch (not running) is connected to the alert
    assert flow["connections"]["Loop not running?"]["main"] == [[{"node": "Alert on Telegram", "type": "main",
                                                                  "index": 0}], []]
