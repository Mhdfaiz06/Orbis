-- Orbis v1 tables (V1_API_AND_DATA.md section 7). Idempotent; never drops or alters existing tables.
-- Only orbis_* tables. RLS is on with no policies: only the backend's own connection (DATABASE_URL) can use them.
-- Apply with: python scripts/apply_orbis_schema.py

create table if not exists orbis_trips (
  trip_code text primary key, name text, region text not null,
  start_date date not null, days int not null check (days between 1 and 7),
  head_itinerary_id text, created_at timestamptz default now());

create table if not exists orbis_members (
  member_id text primary key,
  trip_code text not null references orbis_trips(trip_code) on delete cascade,
  display_name text not null, role text default 'member',
  token_hash text not null, preferences jsonb not null, created_at timestamptz default now());

create table if not exists orbis_itineraries (
  itinerary_id text not null, version int not null, parent_version int,
  trip_code text references orbis_trips(trip_code) on delete set null,
  region text not null, status text not null default 'active',
  source text not null,
  summary text, payload jsonb not null,
  created_at timestamptz default now(),
  primary key (itinerary_id, version));

create table if not exists orbis_itinerary_assets (
  itinerary_id text primary key, matrix jsonb not null, routing jsonb, selection jsonb, candidates jsonb);

create table if not exists orbis_itinerary_stops (
  itinerary_id text not null, version int not null, day int not null, stop_order int not null,
  poi_id text not null, arrival timestamptz, departure timestamptz,
  status text default 'planned', locked boolean default false, added_by text default 'planner',
  primary key (itinerary_id, version, day, stop_order),
  foreign key (itinerary_id, version) references orbis_itineraries(itinerary_id, version) on delete cascade);

create table if not exists orbis_proposals (
  id text primary key, itinerary_id text not null, base_version int not null,
  status text not null default 'pending', source text not null, severity text not null,
  signature text not null, payload jsonb not null,
  created_at timestamptz default now(), expires_at timestamptz, decided_at timestamptz);

create table if not exists orbis_closures (
  id text primary key, region text not null, poi_id text not null,
  from_ts timestamptz not null, to_ts timestamptz not null, reason text, source text default 'manual',
  created_at timestamptz default now());

-- Monitor learning (T7): decisions on proposals of a kind count only after that kind's reset time.
create table if not exists orbis_threshold_resets (
  kind text primary key, reset_at timestamptz not null);

create index if not exists orbis_itin_trip on orbis_itineraries (trip_code);
create index if not exists orbis_prop_itin on orbis_proposals (itinerary_id, status);
create index if not exists orbis_closures_poi on orbis_closures (poi_id, from_ts, to_ts);
create index if not exists orbis_prop_source on orbis_proposals (source, status, decided_at);

alter table orbis_trips enable row level security;
alter table orbis_members enable row level security;
alter table orbis_itineraries enable row level security;
alter table orbis_itinerary_assets enable row level security;
alter table orbis_itinerary_stops enable row level security;
alter table orbis_proposals enable row level security;
alter table orbis_closures enable row level security;
alter table orbis_threshold_resets enable row level security;

-- Curated place details (backend/app/places, docs/webapp/6_PLACE_DETAILS_AND_TRAFFIC_PROMPT.md). Idempotent.
create table if not exists orbis_place_curated (
  poi_id text primary key,
  payload jsonb not null,
  requires_verification boolean not null default false,
  completeness real not null default 0,
  fetched_at timestamp not null,
  expires_at timestamp not null);
create table if not exists orbis_place_raw (
  id bigserial primary key,
  poi_id text not null,
  source text not null,
  payload jsonb not null,
  fetched_at timestamp not null);
create table if not exists orbis_place_review (
  id bigserial primary key,
  poi_id text not null,
  action text not null,
  fields jsonb not null default '{}'::jsonb,
  note text not null default '',
  at timestamp not null);
create table if not exists orbis_api_usage_daily (
  counter text not null,
  day date not null,
  count integer not null default 0,
  primary key (counter, day));

-- Every value learned about a place, per field and source (spec 11 follow-up). Free sources are kept; Google rows have
-- expires_at (at most 30 days, Google's caching terms) and are deleted by the daily sweep.
create table if not exists orbis_place_facts (
  id bigserial primary key,
  poi_id text not null,
  field text not null,
  source text not null,
  value jsonb not null,
  value_key text generated always as (md5(value::text)) stored,
  fetched_at text,
  first_seen text not null,
  last_seen text not null,
  expires_at text,
  unique (poi_id, field, source, value_key));

-- Google Places budget (spec 11): month (Kerala, "YYYY-MM") or day ("YYYY-MM-DD") rows per budget tier, and a call log.
create table if not exists orbis_places_usage (
  month text not null,
  tier text not null,
  count integer not null default 0,
  last_call_at text,
  primary key (month, tier));

create table if not exists orbis_places_calls (
  id bigserial primary key,
  ts text not null,
  place_id text,
  groups text,
  tier text,
  trigger text,
  status text,
  ms integer);

create index if not exists orbis_place_raw_poi on orbis_place_raw (poi_id);
create index if not exists orbis_place_review_poi on orbis_place_review (poi_id);
create index if not exists orbis_place_curated_review on orbis_place_curated (requires_verification, fetched_at);

alter table orbis_place_curated enable row level security;
alter table orbis_place_raw enable row level security;
alter table orbis_place_review enable row level security;
alter table orbis_api_usage_daily enable row level security;
alter table orbis_places_usage enable row level security;
alter table orbis_place_facts enable row level security;
alter table orbis_places_calls enable row level security;
