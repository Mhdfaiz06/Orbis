"""Check the curated data files for mistakes and report how much is still an estimate.

python -m recommender.data_check          # checks data/overrides/*.json and prints a summary
Exit code 1 if any ERROR is found. Estimates are WARNINGS (allowed, but they must be labelled on screen).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MMDD = re.compile(r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")
URL = re.compile(r"^https?://\S+$")
RAIN = {"avoid", "ok", "prefer"}


def _is_url(v) -> bool:
    return isinstance(v, str) and bool(URL.match(v))


def check_place(p: dict, where: str) -> tuple[list[str], list[str]]:
    """Validate one override place dict, returning (errors, warnings)."""

    errors: list[str] = []
    warns: list[str] = []

    if not isinstance(p, dict):
        return [f"{where}: place entry must be an object"], []

    m = p.get("match")
    if not (isinstance(m, list) and m and all(isinstance(x, str) and x.strip() for x in m)):
        errors.append(f"{where}: 'match' must be a non-empty list of place names")

    src = p.get("source")
    if src == "estimate":
        warns.append(f"{where}: values are estimates (source 'estimate'); replace with a URL once checked")
    elif not _is_url(src):
        errors.append(f"{where}: 'source' must be 'estimate' or a web address, got {src!r}")

    d = p.get("visit_duration_minutes")
    if not (isinstance(d, int) and not isinstance(d, bool) and 5 <= d <= 600):
        errors.append(f"{where}: visit_duration_minutes must be a whole number from 5 to 600, got {d!r}")

    if "entry_cost" in p and not (
        isinstance(p["entry_cost"], (int, float))
        and not isinstance(p["entry_cost"], bool)
        and p["entry_cost"] >= 0
    ):
        errors.append(f"{where}: entry_cost must be 0 or more")

    opening_windows = p.get("opening_windows", [])
    if not isinstance(opening_windows, list):
        errors.append(f"{where}: opening_windows must be a list")
    else:
        for i, w in enumerate(opening_windows):
            if not (isinstance(w, list) and len(w) == 2 and all(isinstance(t, str) and HHMM.match(t) for t in w)):
                errors.append(f'{where}: opening_windows[{i}] must look like ["09:00", "17:00"]')
            elif w[0] >= w[1]:
                errors.append(f"{where}: opening_windows[{i}] closes before it opens")

    cw = p.get("closed_weekdays", [])
    if not (
        isinstance(cw, list)
        and all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 6 for x in cw)
    ):
        errors.append(f"{where}: closed_weekdays must be numbers 0 (Monday) to 6 (Sunday)")

    if "rain" in p and p["rain"] not in RAIN:
        errors.append(f"{where}: rain must be one of {sorted(RAIN)}")

    seasonal_closures = p.get("seasonal_closures", [])
    if not isinstance(seasonal_closures, list):
        errors.append(f"{where}: seasonal_closures must be a list")
    else:
        for i, c in enumerate(seasonal_closures):
            w = f"{where}.seasonal_closures[{i}]"
            if not (
                isinstance(c, dict)
                and MMDD.match(str(c.get("from", "")))
                and MMDD.match(str(c.get("to", "")))
            ):
                errors.append(f"{w}: 'from' and 'to' must look like '12-20'")
                continue
            if not c.get("reason"):
                errors.append(f"{w}: add a short 'reason'")
            if c.get("source") == "curated" and not _is_url(c.get("source_url")):
                errors.append(f"{w}: a curated closure needs a 'source_url' (the official notice)")

    return errors, warns


def check_file(path: Path) -> tuple[list[str], list[str], int]:
    """Validate one overrides JSON file, returning (errors, warnings, place_count)."""

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return [f"{path.name}: invalid JSON ({e})"], [], 0

    errors: list[str] = []
    warns: list[str] = []
    places = data.get("places") if isinstance(data, dict) else None
    if not isinstance(places, list):
        return [f"{path.name}: 'places' must be a list"], [], 0

    seen: dict[str, int] = {}
    for i, p in enumerate(places):
        name = (p.get("match") or ["?"])[0] if isinstance(p, dict) else "?"
        e, w = check_place(p, f"{path.name}[{i}] {name}")
        errors += e
        warns += w
        if isinstance(p, dict):
            for n in (p.get("match") or []):
                key = str(n).strip().lower()
                if key in seen and seen[key] != i:
                    errors.append(f"{path.name}: name '{n}' appears in entries {seen[key]} and {i}")
                seen.setdefault(key, i)

    return errors, warns, len(places)


def main(root: str = "data/overrides") -> int:
    """Validate all override JSON files in `root` and print a summary."""

    files = sorted(Path(root).glob("*.json"))
    if not files:
        print(f"no files in {root}")
        return 1

    bad = 0
    for f in files:
        errors, warns, n = check_file(f)
        checked = n - sum("estimates" in w for w in warns)
        print(f"{f.name}: {n} places, {checked} verified, {n - checked} estimates, {len(errors)} errors")
        for e in errors:
            print(" ERROR", e)
        bad += len(errors)

    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
