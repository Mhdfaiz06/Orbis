# MONITORING.md — Observability dashboard

Purpose: show the request flow, agent flow and "what's working under the hood" for demo and debugging.

## Components
- **Trace emitter** (Python helper): context manager `with span("recommend", trace_id): ...` that records input/output summary, duration, status and POSTs to the gateway (fire-and-forget; never breaks the pipeline).
- **Gateway** (FastAPI, can live inside `backend/app`): `POST /trace` stores span; `WS /ws/traces` broadcasts; `GET /api/traces?trace_id=` history. Ring buffer first; Postgres `traces` table later.
- **Dashboard** (`dashboard/`, React + TS + Vite): TanStack Query + WebSocket; React Flow for the pipeline graph; Recharts for latency; Leaflet for the map.
- **LangGraph**: instrument with `.stream()` events → spans (node name, state diff). LangSmith optional.

## Span stages (use these exact names)
`request.received → fetch.pois → recommend.shortlist → recommend.llm → recommend.validate → adapter → routing.matrix → schedule.phase1 → schedule.alns → schedule.local_search → routing.route (one per day) → validate.itinerary → response`
`recommend.shortlist`: input `{candidates}`, output `{input, output, must_visit, reserve, dropped{...}, per_category, worship_cap}`.
`recommend.llm` repeats once per attempt (input `attempt`, `mode` = live | canned | canned_fallback); meta has
`prompt_chars`, `prompt_tokens`, `completion_tokens`, `rejected` (invalid reply) or `fallback` + `fallback_reason`.
`routing.matrix` / `routing.route` (component `routing`): `meta.routing_source` = osrm | cache | haversine |
haversine_fallback (| straight_line for a route); `meta.warning` when OSRM failed.
Replan: `monitor.poll → monitor.normalise → agent.impact → agent.decide → replan.alns → validate.itinerary → routing.route → notify`

## Views
1. **Live flow**: graph of stages, colour by status, latency badges, click → input/output JSON (redact secrets).
2. **Trace timeline**: waterfall per request.
3. **Itinerary map**: before vs after replan with diff highlights.
4. **Health**: service up/down, last fetch time, POI count, LLM errors/validation rejects.
5. **LLM panel**: prompt size, tokens, score breakdown per place, rejected outputs.

## Rules
- Never log API keys or full prompts containing user PII; truncate payloads (≤ 2 KB).
- Emitting must be non-blocking with a short timeout.
- Fallback if time is short: Streamlit page reading the same `/api/traces`.
