"""GET /api/providers: which provider serves each part of the pipeline, its options and fallback.

The Pipeline page reads this to draw the provider map and to link trace stages to providers. Switching is by
environment variable and a restart today (`switching: "restart"`); the shape (id, env, current, options) is what a
later switch endpoint would take. Secrets are never returned, only whether they are configured.
"""

from __future__ import annotations

import os
from typing import Optional

from fastapi import APIRouter, Request

from ..config import get_settings
from ..conditions import config as conditions_config
from ..monitor import config as monitor_config
from ..services import routing
from ..services.poi_repository import POIDataError, load_region_pois

router = APIRouter()


def _configured(name: str) -> bool:
    return bool((os.getenv(name) or "").strip())


def _choice(env: str, current: str, options: list[str]) -> dict:
    return {"env": env, "current": current, "options": options}


def _provider(pid: str, label: str, role: str, stages: list[str], mode: dict, *, fallback: Optional[dict] = None,
              status: str = "ok", note: str = "", details: Optional[dict] = None) -> dict:
    return {"id": pid, "label": label, "role": role, "stages": stages, "mode": mode, "fallback": fallback,
            "status": status, "note": note, "details": details or {}}


def _cache_entries() -> int:
    try:
        return sum(1 for _ in routing.ROUTE_CACHE_DIR.glob("*.json"))
    except OSError:
        return 0


def providers_payload(store: dict, region: str = "munnar", traffic_provider=None, usage_store=None,
                      places_budget: Optional[dict] = None, google_configured: bool = False) -> dict:
    from recommender import recommendation

    settings = get_settings()
    providers = []

    live_ranking = settings.recommender_mode == "live"
    key = _configured("GEMINI_API_KEY")
    providers.append(_provider(
        "ranking", "Place ranking", "Ranks and explains the verified candidate places (never invents places).",
        ["recommend.shortlist", "recommend.llm", "recommend.validate"],
        _choice("RECOMMENDER_MODE", settings.recommender_mode, ["live", "canned"]),
        fallback=_choice("RECOMMENDER_FALLBACK", settings.recommender_fallback, ["none", "canned"]),
        status="warning" if live_ranking and not key else "ok",
        note=("live = Gemini through its OpenAI-compatible endpoint; canned = a fixed, validated ranking (offline)."
              + (" GEMINI_API_KEY is not set." if live_ranking and not key else "")),
        details={"model": recommendation.MODEL, "api_key": "configured" if key else "not set",
                 "timeout_s": recommendation.TIMEOUT_S, "ranking_cache": settings.recommender_cache},
    ))

    providers.append(_provider(
        "routing", "Road routing", "Travel-time matrix and the road shape of each day.",
        ["routing.matrix", "routing.route"],
        _choice("ROUTING_MODE", settings.routing_mode, ["osrm", "haversine"]),
        fallback={"env": None, "current": "haversine_fallback", "options": ["haversine_fallback"],
                  "automatic": True},
        note="OSRM answers are cached on disk; if OSRM fails, straight-line x1.4 estimates are used and labelled.",
        details={"osrm_url": routing.OSRM_URL, "profile": routing.OSRM_PROFILE, "timeout_s": routing.ROUTING_TIMEOUT_S,
                 "cached_answers": _cache_entries()},
    ))

    providers.append(_provider(
        "weather", "Weather", "Hourly forecast for the conditions panel and the monitor.",
        ["conditions.fetch", "conditions.evaluate", "monitor.ingest"],
        _choice("WEATHER_MODE", settings.weather_mode, ["live", "mock"]),
        fallback=_choice("WEATHER_FALLBACK", conditions_config.WEATHER_FALLBACK, ["climatology", "none"]),
        note="live = Open-Meteo; mock = a dry forecast plus any rain set through /api/monitor/mock-weather.",
        details={"provider": "open-meteo" if settings.weather_mode == "live" else "mock",
                 "horizon_days": conditions_config.FORECAST_HORIZON_DAYS},
    ))

    kind = store.get("kind", "memory")
    providers.append(_provider(
        "store", "Itinerary store", "Versions, proposals and closures.",
        ["store.save"],
        _choice("ITINERARY_STORE", "postgres" if kind == "postgres" else ("postgres" if kind == "memory_fallback" else "memory"),
                ["memory", "postgres"]),
        fallback={"env": None, "current": "memory", "options": ["memory"], "automatic": True},
        status="warning" if kind == "memory_fallback" else "ok",
        note=store.get("warning") or ("In memory: lost on restart." if kind != "postgres" else "Supabase Postgres (orbis_* tables)."),
        details={"active": kind, "database_url": "configured" if _configured("DATABASE_URL") else "not set"},
    ))

    token = _configured("MONITOR_TOKEN")
    providers.append(_provider(
        "monitor", "Monitor", "Checks conditions and proposes changes; nothing is applied without Accept.",
        ["monitor.tick", "monitor.ingest", "monitor.impact", "monitor.decide", "monitor.propose", "monitor.validate",
         "monitor.notify", "monitor.accept", "monitor.decline", "agent.update", "agent.impact", "agent.constraints",
         "agent.apply", "agent.replan", "agent.validate", "agent.notify"],
        _choice("MONITOR_EXPLAIN", monitor_config.explain_mode(), ["deterministic", "llm"]),
        status="ok" if token else "warning",
        note="Scheduled by n8n (POST /api/monitor/tick); outside reports go to POST /api/agent/environmental-update." + ("" if token else " MONITOR_TOKEN is not set: tick is off."),
        details={"tick_token": "configured" if token else "not set", "lookahead_hours": monitor_config.lookahead_hours(),
                 "dedup_hours": monitor_config.dedup_hours(), "max_attempts": monitor_config.max_retries(),
                 "orchestration": "LangGraph"},
    ))

    try:
        count = len(load_region_pois(region, settings.data_dir, settings.poi_data_file))
        places_status, places_note = "ok", f"{count} verified places for {region}."
    except POIDataError as e:
        count, places_status, places_note = 0, "error", str(e)

    providers.append(_provider(
        "places", "Place data", "Verified places from OpenStreetMap and Wikidata, plus curated overrides.",
        ["fetch.pois"],
        {"env": "POI_DATA_FILE", "current": settings.poi_data_file.name if settings.poi_data_file else f"{region}_pois.json",
         "options": []},
        status=places_status, note=places_note,
        details={"region": region, "places": count, "data_dir": settings.data_dir.name},
    ))

    if places_budget is not None:
        high = places_budget["tiers"][0]
        providers.append(_provider(
            "google_places", "Google place details", "Opening hours, status, rating and contact for planned stops.",
            ["places.details"],
            {"env": "GOOGLE_PLACES_API_KEY", "current": "google" if google_configured else "off", "options": []},
            fallback={"env": "", "current": "saved and free data (OpenStreetMap, Wikidata, our data)", "options": []},
            status="warning" if places_budget["paused"] or not google_configured else "ok",
            note=(f"Google lookups this month: {high['used']} / {high['cap']} (high tier)."
                  + (" Paused for this month: saved details are shown." if places_budget["paused"] else "")
                  + ("" if google_configured else " No key: free sources only.")),
            details=places_budget,
        ))

    providers.append(_provider(
        "scheduler", "Scheduler", "Builds and repairs the days (insertion, ALNS, exact reorder); deterministic.",
        ["adapter", "schedule.phase1", "schedule.alns", "schedule.local_search", "validate.itinerary", "edit.request",
         "edit.apply", "edit.suggest", "edit.rebuild_day", "edit.validate"],
        {"env": "ALNS_ITERATIONS", "current": str(settings.alns_iterations), "options": []},
        note="In-process; not a swappable provider.",
        details={"alns_iterations": settings.alns_iterations, "seed": settings.random_seed},
    ))

    traffic = settings.traffic_provider
    needs = {"google": "GOOGLE_MAPS_API_KEY", "tomtom": "TOMTOM_API_KEY"}.get(traffic)
    missing = bool(needs) and not _configured(needs)
    degraded = bool(getattr(traffic_provider, "degraded", False))
    details = {"in_use": getattr(traffic_provider, "name", traffic), "degraded": degraded}
    if usage_store is not None:
        from datetime import date

        try:
            cap = int((os.getenv("TRAFFIC_DAILY_CAP") or "").strip() or 2000)
        except ValueError:
            cap = 2000
        details.update({"requests_today": usage_store.usage_count("traffic", date.today().isoformat()), "daily_cap": cap})
    providers.append(_provider(
        "traffic", "Live traffic", "Scales planned drive times by live traffic (live / free-flow per leg).",
        ["routing.traffic", "monitor.traffic"],
        _choice("TRAFFIC_PROVIDER", traffic, ["osrm", "sim", "google", "tomtom", "learned"]),
        fallback={"env": "", "current": "planned times (OSRM)", "options": []},
        status="warning" if missing or degraded else "ok",
        note=("osrm = no live traffic; google = Routes API; tomtom = TomTom Routing (free tier); learned = our own "
              "observed drives." + (f" {needs} is not set, so osrm is used." if missing else "")
              + (" Over TRAFFIC_DAILY_CAP today: planned times until tomorrow." if degraded else "")),
        details=details,
    ))
    return {"switching": "restart", "providers": providers}


@router.get("/api/providers")
def list_providers(request: Request):
    planner = getattr(request.app.state, "planner", None)
    places = getattr(request.app.state, "places", None)
    return providers_payload(getattr(request.app.state, "store", {"kind": "memory", "warning": None}),
                             traffic_provider=getattr(planner, "traffic_provider", None),
                             usage_store=getattr(places, "store", None),
                             places_budget=places.budget.status() if hasattr(places, "budget") else None,
                             google_configured=getattr(places, "google", None) is not None)
