-- Orbis POI store (Supabase Postgres). Apply once:
--   python -m fetch_engine.pipeline --apply-schema
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS pois (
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

CREATE INDEX IF NOT EXISTS pois_geom_idx ON pois USING GIST (geom);
CREATE INDEX IF NOT EXISTS pois_name_trgm_idx ON pois USING GIN (name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS pois_region_cat_idx ON pois (region, category);
