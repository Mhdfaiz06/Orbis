"""PostgreSQL/PostGIS sink (Supabase). Requires ``DATABASE_URL``.

Apply ``fetch_engine/schema.sql`` once, then ``upsert_pois`` is idempotent.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import config
from .models import POI

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def _connect():
    import psycopg  # imported lazily so JSON-only runs need no driver

    return psycopg.connect(config.require_env("DATABASE_URL"))


def apply_schema() -> None:
    with _connect() as conn:
        conn.execute(SCHEMA_PATH.read_text(encoding="utf-8"))


def upsert_pois(pois: list[POI], region: str) -> int:
    sql = """
    INSERT INTO fetched_pois (poi_key, region, name, category, subcategory, latitude, longitude, geom,
                      osm_id, wikidata_id, google_place_id, description, sources, hints)
    VALUES (%(key)s, %(region)s, %(name)s, %(category)s, %(subcategory)s, %(lat)s, %(lon)s,
            ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography,
            %(osm_id)s, %(wikidata_id)s, %(google_place_id)s, %(description)s,
            %(sources)s, %(hints)s::jsonb)
    ON CONFLICT (poi_key) DO UPDATE SET
        name = EXCLUDED.name, category = EXCLUDED.category, subcategory = EXCLUDED.subcategory,
        latitude = EXCLUDED.latitude, longitude = EXCLUDED.longitude,
        geom = EXCLUDED.geom, osm_id = EXCLUDED.osm_id,
        wikidata_id = EXCLUDED.wikidata_id, google_place_id = EXCLUDED.google_place_id,
        description = EXCLUDED.description, sources = EXCLUDED.sources,
        hints = EXCLUDED.hints, updated_at = now()
    """
    rows = [
        {
            "key": p.key, "region": region, "name": p.name, "category": p.category,
            "subcategory": p.subcategory,
            "lat": p.latitude, "lon": p.longitude, "osm_id": p.osm_id,
            "wikidata_id": p.wikidata_id, "google_place_id": p.google_place_id,
            "description": p.description, "sources": p.sources,
            "hints": json.dumps(p.hints),
        }
        for p in pois
    ]
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.executemany(sql, rows)
    return len(rows)
