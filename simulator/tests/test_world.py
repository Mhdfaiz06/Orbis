from datetime import datetime

import pytest


def test_default_weather_is_clear_24_rows(world):
    rows = world.hourly_weather("2026-12-18")
    assert len(rows) == 24
    assert {r["condition"] for r in rows} == {"clear"}
    assert rows[0]["at"] == "2026-12-18T00:00" and rows[23]["at"] == "2026-12-18T23:00"


def test_weather_window_changes_exactly_its_hours(world):
    world.add_weather("2026-12-18", "11:00", "14:00", "rain")
    rows = world.hourly_weather("2026-12-18")
    rainy = [r["at"][11:16] for r in rows if r["condition"] == "rain"]
    assert rainy == ["11:00", "12:00", "13:00"]
    assert rows[11]["precipitation_mm"] > 0 and rows[11]["weather_code"] == 61
    # Another day is untouched.
    assert {r["condition"] for r in world.hourly_weather("2026-12-19")} == {"clear"}


def test_later_weather_window_wins(world):
    world.add_weather("2026-12-18", "10:00", "16:00", "rain")
    world.add_weather("2026-12-18", "12:00", "13:00", "storm")
    rows = world.hourly_weather("2026-12-18")
    assert rows[11]["condition"] == "rain" and rows[12]["condition"] == "storm" and rows[13]["condition"] == "rain"


@pytest.mark.parametrize("args", [
    ("2026-12-18", "14:00", "11:00", "rain"),
    ("2026-12-18", "11:00", "14:00", "snow"),
    ("18-12-2026", "11:00", "14:00", "rain"),
])
def test_bad_weather_rejected(world, args):
    with pytest.raises(ValueError):
        world.add_weather(*args)


def test_traffic_factor(world):
    world.add_traffic("2026-12-18T10:00", "2026-12-18T13:00", 2.5)
    assert world.traffic_factor(datetime(2026, 12, 18, 11)) == 2.5
    assert world.traffic_factor(datetime(2026, 12, 18, 13)) == 1.0
    with pytest.raises(ValueError):
        world.add_traffic("2026-12-18T10:00", "2026-12-18T13:00", 3.5)


def test_closure_and_crowd_rows(world):
    c = world.add_closure("top_station", "2026-12-18T10:00", "2026-12-18T18:00", "landslide")
    assert c["poi_id"] == "top_station" and c["from_ts"] == "2026-12-18T10:00" and c["source"] == "sim"
    k = world.add_crowd("echo_point", "2026-12-18T11:00", "2026-12-18T13:00", "high")
    assert k["level"] == "high"
    with pytest.raises(ValueError):
        world.add_crowd("echo_point", "2026-12-18T11:00", "2026-12-18T13:00", "packed")


def test_traveller_position_uses_world_traffic(world, real):
    world.start_traveller("it1", "punctual")
    world.add_traffic("2026-12-18T10:00", "2026-12-18T11:00", 2.0)
    world.set_clock(now="2026-12-18T11:00")
    p = world.position_for("it1")
    assert p["itinerary_id"] == "it1" and p["minutes_behind"] > 0
    assert world.position_for("nope") is None


def test_reset_clears_all(world):
    world.add_weather("2026-12-18", "11:00", "14:00", "rain")
    world.add_traffic("2026-12-18T10:00", "2026-12-18T13:00", 2.0)
    world.add_closure("a", "2026-12-18T10:00", "2026-12-18T12:00")
    world.add_crowd("a", "2026-12-18T10:00", "2026-12-18T12:00", "high")
    world.start_traveller("it1")
    world.reset()
    s = world.state()
    assert s["weather"] == s["traffic"] == s["closures"] == s["crowd"] == s["travellers"] == []
    assert [e["kind"] for e in s["log"]] == ["reset"]


def test_every_action_is_logged(world):
    world.set_clock(speed=60)
    world.add_weather("2026-12-18", "11:00", "14:00", "rain")
    kinds = [e["kind"] for e in world.state()["log"]]
    assert kinds == ["clock", "weather"]
