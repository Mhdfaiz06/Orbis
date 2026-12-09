"""Build data/<region>_pois.json from the Supabase `fetched_pois` table (no Overpass call)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fetch_engine import config, filters  # noqa: E402  (config loads .env)
from fetch_engine.db import _connect  # noqa: E402
from fetch_engine.export import RECOMMENDER_CATEGORY, to_recommender_json, write_json  # noqa: E402
from fetch_engine.models import POI  # noqa: E402

SQL = """
SELECT name, latitude, longitude, sources, osm_id, wikidata_id, google_place_id, description, hints,
       category, subcategory
FROM fetched_pois
WHERE region = %s
"""


def main() -> int:
    p = argparse.ArgumentParser(description="Build data/<region>_pois.json from Supabase fetched_pois")
    p.add_argument("--region", default="munnar", help=f"one of {sorted(config.REGIONS)}")
    p.add_argument("--out", type=Path, default=None, help="default: data/<region>_pois.json")
    a = p.parse_args()
    out = a.out or ROOT / "data" / f"{a.region}_pois.json"

    try:
        with _connect() as conn, conn.cursor() as cur:
            cur.execute(SQL, (a.region,))
            rows = cur.fetchall()
    except Exception as e:
        print(f"error: cannot read fetched_pois: {e}", file=sys.stderr)
        return 1

    pois = [
        POI(name=r[0], latitude=r[1], longitude=r[2], sources=list(r[3] or []), osm_id=r[4], wikidata_id=r[5],
            google_place_id=r[6], description=r[7], hints=list(r[8] or []), category=r[9], subcategory=r[10])
        for r in rows
    ]
    kept = [poi for poi in filters.drop_non_tourist(pois) if poi.category in RECOMMENDER_CATEGORY]

    if not kept:
        print(f"error: no usable '{a.region}' rows in fetched_pois ({len(rows)} rows read).", file=sys.stderr)
        return 1

    write_json(to_recommender_json(kept, a.region), out)
    print(f"{len(rows)} rows read, {len(kept)} kept -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
