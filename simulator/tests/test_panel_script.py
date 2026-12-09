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
