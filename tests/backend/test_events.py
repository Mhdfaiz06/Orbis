"""POST /api/events and the EventStore (Task Guide 2 v3, sections 6.1-6.2)."""

import re

from backend.app.events.store import (
    LEARNING_SCHEMA_FILE,
    LEARNING_TABLES,
    InMemoryEventStore,
    PostgresEventStore,
    make_event_store,
)
from tests.monitor.conftest import client  # noqa: F401 (fixture)


def event(type_="stop_visited", **extra):
    return {"install_id": "inst-1", "type": type_, "itinerary_id": "it-1", "poi_key": "munnar_001",
            "ts": "2026-11-03T10:00:00", **extra}


def post(client, events):  # noqa: F811
    return client.post("/api/events", json={"events": events})


def stored(client):  # noqa: F811
    return client.app.state.events


def test_valid_events_are_accepted_and_unknown_fields_go_to_payload(client):  # noqa: F811
    r = post(client, [event(), event("stop_added", source="planner", note="added from the list")])
    assert r.status_code == 202 and r.json() == {"accepted": 2, "skipped": 0}
    rows = stored(client).list_events()
    assert [e["type"] for e in rows] == ["stop_visited", "stop_added"]
    assert rows[1]["payload"] == {"source": "planner", "note": "added from the list"}
    assert rows[0]["simulated"] is False and rows[0]["ts"] == "2026-11-03T10:00:00"


def test_a_bad_item_is_skipped_and_the_rest_kept(client):  # noqa: F811
    bad = [event(ts="yesterday"), event(install_id=""), "not an object", event(simulated="yes")]
    r = post(client, [event(), *bad, event("stop_skipped")])
    assert r.status_code == 202 and r.json() == {"accepted": 2, "skipped": 4}
    assert [e["type"] for e in stored(client).list_events()] == ["stop_visited", "stop_skipped"]


def test_fifty_one_events_is_422_and_nothing_is_stored(client):  # noqa: F811
    r = post(client, [event() for _ in range(51)])
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation"
    assert stored(client).list_events() == []
    assert post(client, [event() for _ in range(50)]).json() == {"accepted": 50, "skipped": 0}


def test_unknown_type_is_counted(client):  # noqa: F811
    r = post(client, [event("stop_teleported"), event(), event(None)])
    assert r.json() == {"accepted": 1, "skipped": 2}


def test_sim_mode_flags_events_simulated(client):  # noqa: F811
    client.app.state.runtime.set_mode("sim")
    post(client, [event(), event(simulated=False)])
    assert [e["simulated"] for e in stored(client).list_events()] == [True, False]  # an explicit value wins
    client.app.state.runtime.set_mode("live")
    post(client, [event()])
    assert stored(client).list_events()[-1]["simulated"] is False


def test_leg_completed_also_writes_a_leg_observation(client):  # noqa: F811
    leg = event("leg_completed", poi_key="munnar_002", from_poi="munnar_001", minutes=24, routing_minutes=18,
                ts="2026-11-03T11:00:00+05:30")
    no_minutes = event("leg_completed", from_poi="munnar_001")
    r = post(client, [leg, no_minutes])
    assert r.json() == {"accepted": 1, "skipped": 1}
    (obs,) = stored(client).list_legs()
    assert obs["from_poi"] == "munnar_001" and obs["to_poi"] == "munnar_002"
    assert (obs["minutes"], obs["routing_minutes"], obs["simulated"]) == (24.0, 18.0, False)
    assert obs["depart_ts"] == "2026-11-03T10:36:00"  # ts - minutes when no depart_ts is sent


def test_utc_times_are_stored_as_kerala_time(client):  # noqa: F811
    post(client, [event(ts="2026-11-03T04:30:00Z")])
    assert stored(client).list_events()[0]["ts"] == "2026-11-03T10:00:00"


def test_body_must_be_an_events_list(client):  # noqa: F811
    assert client.post("/api/events", json={"events": "x"}).status_code == 422
    assert client.post("/api/events", json={"items": []}).status_code == 422


# -- stores -------------------------------------------------------------------------------


class FakeConn:
    def __init__(self, log):
        self.log = log

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self.log.append((" ".join(sql.split()), params))
        return self


def test_postgres_store_inserts_events_and_legs():
    log = []
    store = PostgresEventStore("postgresql://fake", connect=lambda dsn: FakeConn(log))
    e = {"install_id": "i", "type": "leg_completed", "itinerary_id": "it", "poi_key": "b", "ts": "2026-11-03T10:00:00",
         "payload": {"from_poi": "a"}, "simulated": True}
    leg = {"install_id": "i", "from_poi": "a", "to_poi": "b", "depart_ts": "2026-11-03T09:40:00", "minutes": 20.0,
           "routing_minutes": None, "simulated": True}
    store.add_events([e], [leg])
    assert [sql.split(" (")[0] for sql, _ in log] == ["insert into trip_events", "insert into leg_observations"]
    assert log[0][1][4].utcoffset().total_seconds() == 5.5 * 3600  # stored with the Kerala offset
    assert log[0][1][6] is True and log[1][1][6] is True


def test_event_store_follows_the_itinerary_store():
    assert isinstance(make_event_store("memory"), InMemoryEventStore)
    assert isinstance(make_event_store("memory_fallback", "postgresql://x"), InMemoryEventStore)
    assert isinstance(make_event_store("postgres", "postgresql://x"), PostgresEventStore)


def test_learning_schema_is_additive_and_secured():
    sql = LEARNING_SCHEMA_FILE.read_text(encoding="utf-8").lower()
    created = re.findall(r"create table if not exists (\w+)", sql)
    secured = re.findall(r"alter table (\w+) enable row level security", sql)
    assert sorted(created) == sorted(LEARNING_TABLES) == sorted(secured)
    assert not re.search(r"\b(drop|truncate|delete from|alter column|create policy)\b", sql)
