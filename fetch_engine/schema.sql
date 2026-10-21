-- Orbis fetched POI store (Supabase Postgres). Apply once:
--   python -m fetch_engine.pipeline --apply-schema
-- Kept separate from the hand-designed `pois` table (district/climate model)
-- that already exists in the shared Supabase project.
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS fetched_pois (
    id              BIGSERIAL PRIMARY KEY,
    poi_key         TEXT UNIQUE NOT NULL,
    region          TEXT NOT NULL,
    name            TEXT NOT NULL,
    category        TEXT,
    latitude        DOUBLE PRECISION NOT NULL,
    longitude       DOUBLE PRECISION NOT NULL,
    geom            GEOGRAPHY(Point, 4326) NOT NULL,
    osm_id          TEXT,
    wikidata_id     TEXT,
    google_place_id TEXT,
    description     TEXT,
    sources         TEXT[] NOT NULL DEFAULT '{}',
    hints           JSONB NOT NULL DEFAULT '[]',
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- worship_site sub-type: church | temple | mosque (added 2026-10-21).
ALTER TABLE fetched_pois ADD COLUMN IF NOT EXISTS subcategory TEXT;

-- No policies: only the owner (the pipeline's postgres role) can read/write;
-- the public Supabase API sees nothing.
ALTER TABLE fetched_pois ENABLE ROW LEVEL SECURITY;

CREATE INDEX IF NOT EXISTS fetched_pois_geom_idx ON fetched_pois USING GIST (geom);
CREATE INDEX IF NOT EXISTS fetched_pois_name_trgm_idx ON fetched_pois USING GIN (name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS fetched_pois_region_cat_idx ON fetched_pois (region, category);
