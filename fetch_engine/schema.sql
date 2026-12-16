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
-- Runtime place imports start as provisional until verified against curated sources (M4.2).
ALTER TABLE fetched_pois ADD COLUMN IF NOT EXISTS confidence TEXT DEFAULT 'curated';
ALTER TABLE fetched_pois ADD COLUMN IF NOT EXISTS defaulted TEXT[] NOT NULL DEFAULT '{}';

-- No policies: only the owner (the pipeline's postgres role) can read/write;
-- the public Supabase API sees nothing.
ALTER TABLE fetched_pois ENABLE ROW LEVEL SECURITY;

CREATE INDEX IF NOT EXISTS fetched_pois_geom_idx ON fetched_pois USING GIST (geom);
CREATE INDEX IF NOT EXISTS fetched_pois_name_trgm_idx ON fetched_pois USING GIN (name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS fetched_pois_region_cat_idx ON fetched_pois (region, category);

-- Place signals (V3 M1: cached external ratings, review counts, price levels with expiry).
CREATE TABLE IF NOT EXISTS orbis_place_signals (
    poi_key      TEXT NOT NULL,
    source       TEXT NOT NULL, -- google | wikidata | osm | llm | web
    rating       DOUBLE PRECISION, -- 0-5, null when unknown
    rating_count INTEGER,
    price_level  SMALLINT,
    season_note  TEXT,
    fetched_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at   TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (poi_key, source)
);

-- Monthly hazard and tourism demand signals per place (V3 M1).
CREATE TABLE IF NOT EXISTS orbis_place_season (
    poi_key      TEXT NOT NULL,
    month        SMALLINT NOT NULL CHECK (month BETWEEN 1 AND 12),
    hazard       DOUBLE PRECISION,
    hazard_level TEXT,
    demand_index DOUBLE PRECISION CHECK (demand_index IS NULL OR (demand_index >= 0 AND demand_index <= 1)),
    source       TEXT NOT NULL,
    source_url   TEXT,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (poi_key, month)
);

ALTER TABLE orbis_place_signals ENABLE ROW LEVEL SECURITY;
ALTER TABLE orbis_place_season ENABLE ROW LEVEL SECURITY;

CREATE INDEX IF NOT EXISTS place_signals_expires_idx ON orbis_place_signals (expires_at);
