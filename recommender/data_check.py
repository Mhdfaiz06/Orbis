"""Check the curated data files for mistakes and report how much is still an estimate.

python -m recommender.data_check          # checks data/overrides/*.json and prints a summary
Exit code 1 if any ERROR is found. Estimates are WARNINGS (allowed, but they must be labelled on screen).
"""

from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

from .shortlist import haversine_km, normalise_name

HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MMDD = re.compile(r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")
URL = re.compile(r"^https?://\S+$")
RAIN = {"avoid", "ok", "prefer"}

RECOMMENDER_CATEGORIES = frozenset({
    "historical", "nature", "religious", "museum", "adventure",
    "wildlife", "shopping", "viewpoint", "beach", "leisure",
})
TAXONOMY_CATEGORIES = frozenset({
    "heritage_monument", "natural_landscape", "worship_site", "museum_gallery",
    "adventure_sports", "wildlife_reserve", "local_market", "viewpoint",
    "beach_waterfront", "urban_leisure",
})
VALID_CATEGORIES = RECOMMENDER_CATEGORIES | TAXONOMY_CATEGORIES
SUBCATEGORY_REQUIREMENTS = {
    "religious": frozenset({"church", "mosque", "temple"}),
    "worship_site": frozenset({"church", "mosque", "temple"}),
}
FETCH_SOURCES = frozenset({"osm", "wikidata", "google"})
DUPLICATE_COORD_RADIUS_KM = 0.1


def _is_url(v) -> bool:
    return isinstance(v, str) and bool(URL.match(v.strip()))


def _classify_source(value) -> str:
    """Classify a single source value as 'estimate', 'valid', or 'invalid'."""

    if not isinstance(value, str):
        return "invalid"
    cleaned = value.strip()
    if not cleaned:
        return "invalid"
    if cleaned.lower() == "estimate":
        return "estimate"
    if cleaned.lower() in FETCH_SOURCES or _is_url(cleaned):
        return "valid"
    return "invalid"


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
    src_kind = _classify_source(src)
    if src_kind == "estimate":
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


def _valid_coord(value, lo: float, hi: float) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and lo <= float(value) <= hi
    )


def _is_placeholder_description(name: str, description: str) -> bool:
    return bool(
        re.fullmatch(
            re.escape(name.strip()) + r"\s*\([^)]*\)\.?",
            description.strip(),
            re.IGNORECASE,
        )
    )


def _extract_poi_id(p: dict, where: str, errors: list[str]) -> str | None:
    if "poi_id" in p:
        raw_id = p.get("poi_id")
    elif "poi_key" in p:
        raw_id = p.get("poi_key")
    else:
        raw_id = None

    if not isinstance(raw_id, str) or not raw_id.strip():
        errors.append(f"{where}: missing or empty 'poi_id'")
        return None
    return raw_id.strip()


def _check_description(
    p: dict,
    name: str | None,
    where: str,
    errors: list[str],
    warns: list[str],
) -> None:
    desc = p.get("description")
    if desc is None:
        warns.append(f"{where}: missing description (NULL/absent)")
        return
    if not isinstance(desc, str):
        errors.append(f"{where}: 'description' must be a string, got {type(desc).__name__}")
        return
    if not desc.strip():
        warns.append(f"{where}: empty description")
        return
    if name and _is_placeholder_description(name, desc):
        warns.append(f"{where}: generated placeholder description {desc!r}")


def _check_subcategory(
    p: dict,
    category: str | None,
    where: str,
    errors: list[str],
    warns: list[str],
) -> None:
    allowed = SUBCATEGORY_REQUIREMENTS.get(category or "")
    sub = p.get("subcategory")
    if allowed is not None:
        if sub is None or (isinstance(sub, str) and not sub.strip()):
            warns.append(
                f"{where}: missing optional 'subcategory' for '{category}' "
                f"(expected one of {sorted(allowed)})"
            )
        elif not isinstance(sub, str) or sub.strip().lower() not in allowed:
            errors.append(
                f"{where}: invalid subcategory {sub!r} for '{category}'; "
                f"expected one of {sorted(allowed)}"
            )
    elif sub is not None and not isinstance(sub, str):
        errors.append(f"{where}: 'subcategory' must be a string or null, got {type(sub).__name__}")


def _check_poi_source(p: dict, where: str, errors: list[str], warns: list[str]) -> None:
    if "sources" in p and p["sources"] is not None:
        sources = p["sources"]
        if not isinstance(sources, list) or not sources:
            errors.append(f"{where}: 'sources' must be a non-empty list of sources")
            return
        kinds = [_classify_source(s) for s in sources]
        bad = [s for s, k in zip(sources, kinds) if k == "invalid"]
        if bad:
            errors.append(f"{where}: invalid entries in 'sources': {bad!r}")
        if "estimate" in kinds:
            warns.append(f"{where}: source includes 'estimate' (unverified)")
        return

    src = p.get("source") if "source" in p else p.get("override_source")
    if src is None:
        warns.append(f"{where}: missing source information")
        return

    kind = _classify_source(src)
    if kind == "estimate":
        warns.append(f"{where}: source is 'estimate' (unverified)")
        return
    if kind == "valid":
        return
    errors.append(
        f"{where}: invalid 'source' {src!r}; expected a URL, 'estimate', or one of {sorted(FETCH_SOURCES)}"
    )


def check_poi(p: dict, where: str = "poi") -> tuple[list[str], list[str]]:
    """Validate one POI dataset record, returning (errors, warnings)."""

    errors: list[str] = []
    warns: list[str] = []

    if not isinstance(p, dict):
        return [f"{where}: POI entry must be an object"], []

    _extract_poi_id(p, where, errors)

    raw_name = p.get("name")
    name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else None
    if name is None:
        errors.append(f"{where}: missing or empty 'name'")

    raw_cat = p.get("category")
    category = raw_cat.strip() if isinstance(raw_cat, str) and raw_cat.strip() else None
    if category is None:
        errors.append(f"{where}: missing or empty 'category'")
    elif raw_cat != category or category not in VALID_CATEGORIES:
        errors.append(f"{where}: invalid category {raw_cat!r}")

    if not _valid_coord(p.get("latitude"), -90.0, 90.0):
        errors.append(f"{where}: latitude must be between -90 and 90, got {p.get('latitude')!r}")
    if not _valid_coord(p.get("longitude"), -180.0, 180.0):
        errors.append(f"{where}: longitude must be between -180 and 180, got {p.get('longitude')!r}")

    _check_description(p, name, where, errors, warns)
    _check_subcategory(p, category, where, errors, warns)
    _check_poi_source(p, where, errors, warns)

    return errors, warns


def check_poi_dataset(pois, where: str = "pois") -> tuple[list[str], list[str]]:
    """Validate a list of POI dataset records and cross-record duplicates."""

    if not isinstance(pois, list):
        return [f"{where}: POI dataset must be a list"], []

    errors: list[str] = []
    warns: list[str] = []
    seen_ids: dict[str, int] = {}
    coord_index: list[tuple[int, str, float, float]] = []

    for i, p in enumerate(pois):
        label = (p.get("name") or p.get("poi_id") or "?") if isinstance(p, dict) else "?"
        item_where = f"{where}[{i}] {label}"
        e, w = check_poi(p, item_where)
        errors += e
        warns += w

        if not isinstance(p, dict):
            continue

        pid = p.get("poi_id") if "poi_id" in p else p.get("poi_key")
        if isinstance(pid, str) and pid.strip():
            key = pid.strip()
            if key in seen_ids:
                errors.append(f"{where}: duplicate poi_id '{key}' at indices {seen_ids[key]} and {i}")
            else:
                seen_ids[key] = i

        raw_name = p.get("name")
        lat, lon = p.get("latitude"), p.get("longitude")
        if isinstance(raw_name, str) and raw_name.strip() and _valid_coord(lat, -90.0, 90.0) and _valid_coord(lon, -180.0, 180.0):
            norm_name = normalise_name(raw_name)
            if norm_name:
                for prev_i, prev_norm, prev_lat, prev_lon in coord_index:
                    if prev_norm == norm_name and haversine_km((float(lat), float(lon)), (prev_lat, prev_lon)) <= DUPLICATE_COORD_RADIUS_KM:
                        warns.append(
                            f"{where}: duplicate normalized name '{raw_name}' at matching coordinates "
                            f"(indices {prev_i} and {i})"
                        )
                coord_index.append((i, norm_name, float(lat), float(lon)))

    return errors, warns


def check_poi_file(path: Path) -> tuple[list[str], list[str], int]:
    """Validate one POI dataset JSON file, returning (errors, warnings, poi_count)."""

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return [f"{path.name}: invalid JSON ({e})"], [], 0

    if not isinstance(data, list):
        return [f"{path.name}: POI dataset must be a JSON list"], [], 0

    errors, warns = check_poi_dataset(data, path.name)
    return errors, warns, len(data)


def main(root: str = "data/overrides") -> int:
    """Validate override files in `root`, or a single POI/override JSON file."""

    target = Path(root)
    if target.is_file():
        try:
            payload = json.loads(target.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            print(f"{target.name}: invalid JSON ({e})")
            return 1
        if isinstance(payload, list):
            errors, warns, n = check_poi_file(target)
            print(f"{target.name}: {n} POIs, {len(warns)} warnings, {len(errors)} errors")
        else:
            errors, warns, n = check_file(target)
            checked = n - sum("estimates" in w for w in warns)
            print(f"{target.name}: {n} places, {checked} verified, {n - checked} estimates, {len(errors)} errors")
        for w in warns:
            print(" WARN", w)
        for e in errors:
            print(" ERROR", e)
        return 1 if errors else 0

    files = sorted(target.glob("*.json"))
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
