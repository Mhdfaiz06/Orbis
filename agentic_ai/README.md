# Orbis agent: environmental updates

A LangGraph agent that takes an outside report about a trip (a place closed, rain, the traveller running late) and
proposes a replanned itinerary. Nothing changes until the traveller accepts the proposal.

It started as the standalone prototype by Lakshmi Krishna V R (branch `lakshmi-new`, `agentic_ai/`). The node names,
the state keys and the `/environmental-update` path are kept. It now runs inside the Orbis backend on real itineraries.

## Run

```bash
python -m agentic_ai.demo                      # offline: plan Munnar, close a stop by name, show and accept the proposal
pytest -q tests/agentic_ai                     # offline tests
uvicorn backend.app.main:app --port 8000       # the agent routes are part of the backend
uvicorn agentic_ai.app.main:app --port 8000    # same app (the prototype's entry point)
```

On the dashboard, use **Report a closure** in the conditions panel (live backend only). The proposal appears in the
usual banner, and the run appears on the Pipeline page as `agent.*` steps.

## API

`POST /api/agent/environmental-update` (also `POST /environmental-update`)

```json
{
  "trip_id": "<itinerary_id>",
  "environmental_data": {
    "closures": [{"location": "Eravikulam National Park", "status": "closed", "reason": "Closed for the day"}],
    "weather": {"rain": {"2026-12-10": [["13:00", "17:00"]]}},
    "delay": {"day": 1, "minutes": 40, "from_time": "10:00"}
  }
}
```

- **closures**: each names a verified place by `poi_id` or `location` (its name, case-insensitive).
  - `status` is `closed` or `open`. `open` lifts the agent's own closures for that place.
  - `from` and `to` are optional. Without them, the closure covers the whole trip.
  - A name that is not a verified place of the region is refused with a 422. The agent never guesses a place.
- **weather.rain**: hour windows on trip days. Accepted only with `WEATHER_MODE=mock`; in live mode the forecast is used.
- **delay**: shifts the rest of that day.

The reply keeps the prototype's keys:
- `trip_id`, `impact_detected`, `affected_activities`, `constraints`
- `updated_itinerary`, `validation_result`, `replanning_required`
- `itinerary` (the head version, with stops as `activities`)

It adds these:
- `status`: `no_impact`, `proposed`, `already_proposed`, `rejected` or `no_change`
- `reason`, `applied`, `warnings` and `trace_id`
- `proposal`: the same shape as `GET /api/proposals`

`GET /api/agent/graph` lists the nodes and edges.

## Graph

```
impact_analyzer -> constraint_generator -> apply_constraints -> (stop affected?) -> replanner -> validator -> notify
                                                              \-> end (no stop affected)
```

| Node | Does |
|------|------|
| impact_analyzer | Finds the stops of the head version that the report touches, by poi_id and time |
| constraint_generator | Builds the constraints: `remove_activity`, `avoid_place`, `reopen_place`, `avoid_rain` and `shift_for_delay` |
| apply_constraints | Registers closures (source `agent`), lifts reopened ones and sets reported rain; repeating a report adds nothing |
| replanner | Runs the backend monitor's LangGraph check as a dry run over the whole remaining trip; the monitor retries with the next scheduler seed up to `MONITOR_MAX_RETRIES` times |
| validator | Rejects a plan with a closed or unverified stop, a scheduler violation, or a dropped user-added stop; rain left on a stop is only a warning |
| notify | Stores a valid proposal (pending, consent-gated); an invalid one becomes `rejected` and is not stored |

## Changes from the prototype

- **No invented places.** The prototype's replanner added a hard-coded "Tea Garden Visit". The replacement now comes from the scheduler and the stored ranking of verified places.
- **Real itineraries.** The prototype read `data/itinerary.json`. The agent now reads the stored itinerary by `trip_id` and matches by poi_id and time, not by a location string.
- **Bounded retries.** The prototype's `validator -> constraint_generator` loop had no limit. Retries are now bounded in the monitor, and a plan that still fails is rejected (CLAUDE.md: reject, don't repair silently).
- **Consent.** The agent proposes a change; it does not apply one.
- **Secrets.** The OAuth client file that was uploaded on that branch is not carried over, and `client_secret*.json` is now ignored by git.
