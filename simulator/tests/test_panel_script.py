"""The panel's JavaScript must parse: a literal newline inside a string (simulator/panel.html, the monitor tooltip)
stopped the whole panel script from running and no Python test noticed. Extract every inline <script> and run
`node --check` on it; skipped when node is not installed."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

PANEL = Path(__file__).resolve().parents[1] / "panel.html"


def test_panel_inline_script_parses(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")

    scripts = re.findall(r"<script>(.*?)</script>", PANEL.read_text(encoding="utf-8"), flags=re.S)
    assert scripts, "panel.html has no inline <script>"

    source = tmp_path / "panel.js"
    source.write_text("\n".join(scripts), encoding="utf-8")
    result = subprocess.run([node, "--check", str(source)], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr


def test_panel_has_the_vehicle_map_with_a_fallback():
    """Spec 8: the vehicle card, a pinned MapLibre from an allowed CDN, and a fallback when the map cannot load."""
    html = PANEL.read_text(encoding="utf-8")
    assert 'src="https://cdn.jsdelivr.net/npm/maplibre-gl@5.24.1/dist/maplibre-gl.js"' in html
    for needle in ("function initMap", "function vehicleFallback", 'id="v-fallback"', 'id="v-set"', 'id="v-poi"',
                   'id="v-speed"', 'id="v-park"', 'id="v-leave"', "/sim/control/vehicle/leave", "/sim/control/vehicle", "setInterval(pollVehicle, 1000)"):
        assert needle in html, needle
    # the map is optional: without the library the panel says so instead of throwing
    assert 'if (!window.maplibregl) return vehicleFallback(' in html


def test_panel_has_the_events_card():
    """Spec 9: the Events card spawns located events (no stacking: the server merges), draws circles, deletes."""
    html = PANEL.read_text(encoding="utf-8")
    for needle in ('id="e-kinds"', 'data-kind="heavy_rain"', 'data-kind="road_closed"', 'data-kind="traffic_jam"',
                   'id="e-where"', 'value="ahead2"', 'id="e-clear"', "/sim/control/event", "/sim/control/events/clear",
                   "function drawEvents", "vevents-fill", "setInterval(pollEvents, 2000)"):
        assert needle in html, needle
