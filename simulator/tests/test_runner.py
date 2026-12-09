import pytest

from simulator.runner import ScenarioNotFound, list_scenarios, run_scenario

ALL = {"rain_at_noon", "lingerer_delay", "landslide_closure", "traffic_jam"}


def test_four_scenarios_exist():
    assert {s["name"] for s in list_scenarios()} == ALL


@pytest.mark.parametrize("name", sorted(ALL))
def test_every_scenario_runs(world, name):
    out = run_scenario(world, name, "it1")
    assert out["steps"]
    assert world.position_for("it1") is not None
    assert world.clock.speed == 60


def test_rain_at_noon_leaves_rain_on_the_clock_day(world):
    run_scenario(world, "rain_at_noon")
    assert world.state()["weather"] == [{"date": "2026-12-18", "from": "12:00", "to": "15:00", "condition": "rain"}]
    rows = world.hourly_weather("2026-12-18")
    assert rows[12]["condition"] == "rain" and rows[11]["condition"] == "clear"


def test_landslide_closes_top_station(world):
    run_scenario(world, "landslide_closure")
    assert [c["poi_id"] for c in world.closures] == ["top_station"]
    assert world.traffic_windows()[0]["factor"] == 2.0


@pytest.mark.parametrize("bad", ["nope", "../server", ""])
def test_unknown_scenario(world, bad):
    with pytest.raises(ScenarioNotFound):
        run_scenario(world, bad)
