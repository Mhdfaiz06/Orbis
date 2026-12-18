"""Fetch Kerala's districts from OpenStreetMap into data/<district>_pois.json (spec 16 section 4.3, spec 18).

    python scripts/ingest_districts.py                 # every district not done yet, in RUN_ORDER
    python scripts/ingest_districts.py --only kottayam thrissur
    python scripts/ingest_districts.py --report        # counts per district x category from the files

Polite and resumable: one query group at a time inside the district's admin boundary (an Overpass area), a pause
between groups, back-off on 429/5xx (fetch_engine/http.py), a descriptive User-Agent (OSM_USER_AGENT), and every raw
answer cached under data/raw/ (git-ignored). data/raw/ingest_checkpoint.json records which district x group is done;
a re-run skips those. The files are what the backend serves for the expo; the database is not written (a district
upsert would re-label rows of the preset areas that share poi_keys).
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fetch_engine import config, dedup, filters  # noqa: E402
from fetch_engine.districts import BY_KEY, RUN_ORDER, data_status, match_boundary  # noqa: E402
from fetch_engine.enrichment import llm_categorize  # noqa: E402
from fetch_engine.export import to_recommender_json, write_json  # noqa: E402
from fetch_engine.http import FetchError, request_json  # noqa: E402
from fetch_engine.sources import osm_source  # noqa: E402

log = logging.getLogger("ingest")

RAW = ROOT / "data" / "raw"
CHECKPOINT = RAW / "ingest_checkpoint.json"
DATA = ROOT / "data"

# the existing groups plus what the interests need (spec 16 4.3); meals stay as they are (cut for the expo)
GROUPS: dict[str, str] = {
    **osm_source.GROUPS,
    "plantation": 'nwr["landuse"="plantation"]["name"]',
    "tea": 'nwr["crop"="tea"]["name"]',
}

BOUNDARY_QUERY = """[out:json][timeout:120];
area["name"="Kerala"]["admin_level"="4"]->.k;
rel(area.k)["boundary"="administrative"]["admin_level"="5"];
out tags;"""

GROUP_DELAY_S = max(4.0, config.OVERPASS_GROUP_DELAY_S)


def group_query(area_id: int, group: str) -> str:
    return f"[out:json][timeout:120][maxsize:67108864];\n({GROUPS[group]}(area:{area_id}););\nout center tags;"


def load_checkpoint() -> dict:
    try:
        return json.loads(CHECKPOINT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_checkpoint(cp: dict) -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    CHECKPOINT.write_text(json.dumps(cp, indent=1, sort_keys=True), encoding="utf-8")


def boundary_areas(fetch: Callable = request_json) -> dict[str, int]:
    """district key -> Overpass area id (3600000000 + relation id)."""
    payload = fetch("POST", config.OVERPASS_URLS, namespace="overpass", cache_key=BOUNDARY_QUERY,
                    data={"data": BOUNDARY_QUERY})
    out = {}
    for el in payload.get("elements", []):
        key = match_boundary(el.get("tags") or {})
        if key and key not in out:
            out[key] = 3600000000 + int(el["id"])
    return out


_HOURS = re.compile(r"^(?:mo-su\s+)?(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})$", re.IGNORECASE)


def simple_hours(value: str | None):
    """[["HH:MM", "HH:MM"]] for an every-day OSM opening_hours like "09:00-17:00" or "Mo-Su 09:00-17:00", else None
    (anything more complex stays unknown rather than half-read)."""
    if not value:
        return None
    if value.strip().lower() == "24/7":
        return [["00:00", "23:59"]]
    m = _HOURS.match(value.strip())
    if not m:
        return None
    h1, m1, h2, m2 = (int(x) for x in m.groups())
    if not (0 <= h1 < 24 and 0 <= h2 <= 24 and (h1, m1) < (h2, m2)):
        return None
    return [[f"{h1:02d}:{m1:02d}", f"{min(h2, 23):02d}:{m2 if h2 < 24 else 59:02d}"]]


def ingest(key: str, area_id: int, cp: dict, fetch: Callable = request_json, sleep: Callable = time.sleep) -> dict:
    """Fetch every group of one district (skipping groups done before), write data/<key>_pois.json, return stats."""
    done = cp.setdefault(key, {})
    elements: dict[str, dict] = {}
    for group in GROUPS:
        query = group_query(area_id, group)
        try:
            payload = fetch("POST", config.OVERPASS_URLS, namespace="overpass", cache_key=query, data={"data": query})
        except FetchError as e:
            log.warning("%s/%s failed: %s", key, group, e)
            done[group] = "failed"
            save_checkpoint(cp)
            continue
        was_done = done.get(group) == "ok"
        done[group] = "ok"
        save_checkpoint(cp)
        for el in payload.get("elements", []):
            elements[f"{el.get('type')}/{el.get('id')}"] = el
        if not was_done:
            sleep(GROUP_DELAY_S)
    raws = osm_source.parse_elements({"elements": list(elements.values())})
    pois = llm_categorize.categorize(filters.drop_non_tourist(dedup.deduplicate(raws)), use_llm=False)
    rows = to_recommender_json(pois, key, include_ids=True)
    by_osm = {el_id: el for el_id, el in elements.items()}
    with_hours = 0
    for row in rows:
        tags = (by_osm.get(row.get("osm_id") or "") or {}).get("tags") or {}
        hours = simple_hours(tags.get("opening_hours"))
        if hours:
            row["opening_windows"] = hours
            with_hours += 1
        if tags.get("wheelchair") in ("yes", "no"):
            row["wheelchair_accessible"] = tags["wheelchair"] == "yes"
        row.pop("poi_key", None)
    failed = [g for g, s in done.items() if s != "ok"]
    if rows:
        write_json(rows, DATA / f"{key}_pois.json")
    cats = Counter(r["category"] for r in rows)
    return {"district": key, "places": len(rows), "categories": dict(cats), "with_hours": with_hours,
            "failed_groups": failed, "status": data_status(len(rows), len(cats))}


def report() -> list[dict]:
    out = []
    for key in RUN_ORDER:
        path = DATA / f"{key}_pois.json"
        rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        cats = Counter(r["category"] for r in rows)
        out.append({"district": key, "places": len(rows), "categories": dict(cats),
                    "with_hours": sum(1 for r in rows if r.get("opening_windows")),
                    "status": data_status(len(rows), len(cats))})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", help="district keys (default: all in RUN_ORDER)")
    ap.add_argument("--report", action="store_true", help="print counts from the files and exit")
    ap.add_argument("--redo", action="store_true", help="refetch districts already complete")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.report:
        print(json.dumps(report(), indent=1))
        return 0

    config.CACHE_DIR = RAW / "overpass"
    cp = load_checkpoint()
    try:
        areas = boundary_areas()
    except FetchError as e:
        print(f"error: district boundaries: {e}", file=sys.stderr)
        return 1
    log.info("boundaries found: %s", sorted(areas))
    keys = args.only or list(RUN_ORDER)
    for key in keys:
        if key not in BY_KEY:
            print(f"error: unknown district {key!r}", file=sys.stderr)
            return 1
        if key not in areas:
            log.error("%s: no admin boundary found; skipped", key)
            continue
        if not args.redo and cp.get(key) and all(cp[key].get(g) == "ok" for g in GROUPS) and \
                (DATA / f"{key}_pois.json").exists():
            log.info("%s: done before; skipped", key)
            continue
        started = time.time()
        stats = ingest(key, areas[key], cp)
        stats["seconds"] = round(time.time() - started)
        print(json.dumps(stats), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
