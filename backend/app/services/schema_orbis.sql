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
