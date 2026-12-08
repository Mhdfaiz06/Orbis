-- Learning engine tables (Task Guide 2 v3, sections 6.1-6.4). Idempotent: create if not exists only, never drops.
-- Kept apart from schema_orbis.sql, which holds orbis_* tables only. RLS on, no policies: only the backend's
-- connection (DATABASE_URL) can use them. Applied together with schema_orbis.sql by scripts/apply_orbis_schema.py.

-- simulated = true marks rows from the simulator (scripts/simulate_trips.py, sim mode) so they can be told apart.
create table if not exists trip_events (
  id bigserial primary key, install_id text, type text, itinerary_id text, poi_key text, ts timestamptz,
  payload jsonb, simulated boolean not null default false, received_at timestamptz default now());

create table if not exists place_stats (
  poi_key text, month date, adds real, removes real, skips real, visits real, updated_at timestamptz,
  primary key (poi_key, month));

create table if not exists co_visits (
  poi_a text, poi_b text, count real, updated_at timestamptz,
  primary key (poi_a, poi_b),
  check (poi_a < poi_b));

create table if not exists leg_observations (
  id bigserial primary key, install_id text, from_poi text, to_poi text, depart_ts timestamptz,
  minutes real, routing_minutes real, simulated boolean not null default false);

create table if not exists leg_stats (
  from_poi text, to_poi text, hour_bucket int, day_type text, median real, p90 real, ratio real, n int,
  primary key (from_poi, to_poi, hour_bucket, day_type));

create table if not exists place_peak (
  poi_key text, weekday int, hour int, level real, n int,
  primary key (poi_key, weekday, hour));

-- One row per learning job run (POST /api/learning/run, python -m learning.aggregate, the nightly n8n flow).
create table if not exists learning_runs (
  id bigserial primary key, ran_at timestamptz not null, took_ms int, rows jsonb, events int, simulated_events int);

create index if not exists trip_events_type_ts on trip_events (type, ts);
create index if not exists trip_events_itin on trip_events (itinerary_id);

alter table trip_events enable row level security;
alter table place_stats enable row level security;
alter table co_visits enable row level security;
alter table leg_observations enable row level security;
alter table leg_stats enable row level security;
alter table place_peak enable row level security;
alter table learning_runs enable row level security;
