import logging
import os
from datetime import timedelta
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from agentic_ai.app.routes import router as agent_router

from .api.regions import router as regions_router
from .api.discover import router as discover_router
from .api.places_v3 import router as places_v3_router
from .api.providers import router as providers_router
from .api.routes import router
from .capabilities import router as capabilities_router
from .groups.routes import router as groups_router
from .groups.service import GroupService
from .groups.store import make_trip_store
from .live import LiveService
from .monitor import config as monitor_config
from .monitor.graph import run_check
from .monitor.routes import _now as monitor_now, router as monitor_router
from .monitor.service import MonitorService
from .monitor.store import make_monitor_store
from .config import REPO_ROOT, get_settings
from .events.learning_routes import router as learning_router
from .events.routes import router as events_router
from .events.store import make_event_store
from learning.affinity import LearnedPreferences
from .monitor.loop import MonitorLoop
from .monitor.n8n_bridge import N8nSync
from .reminders.routes import ReminderDispatcher
from .reminders.routes import router as reminders_router
from .places.routes import router as places_router
from .places.service import PlaceDetailsService
from .places.llm import make_llm
from .places.sources import GooglePlaces, Wikidata
from .places.budget import Budget, make_ledger
from .places.caps import DailyCap
from .places.store import make_place_store
from .push.routes import router as push_router
from .push.service import make_push_service
from .observability import TraceMiddleware, configure_trace_store
from .runtime.live_ports import bind_live
from .runtime.mode import RuntimeState, set_runtime
from .runtime.routes import router as runtime_router
from .services.editing import EditService
from .services.pg_store import make_repository
from .services.places_v3 import PlacesV3Service, make_fetched_poi_store_with_status
from .services.planner import PlannerService
from .signals import make_signal_store
from .static_serving import frontend_built, mount_frontends
from .traffic.providers import make_provider

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


def _int_env(name: str, default: int) -> int:
    try:
        return int((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


def _poi_lookup(settings, fetched_store_getter=None):
    """poi_id -> the stored POI (data/<region>_pois.json) with its "region". The region is the id's prefix
    (munnar_012 -> munnar); ids without one (fixtures) are looked for in every region file. A place imported
    through /api/places/import (provisional, in the fetched-POI store) is found last."""

    from .services.poi_repository import (
        POIDataError,
        load_region_pois,
        normalize_fetched_poi_for_recommender,
    )

    def find(region: str, poi_id: str) -> dict | None:
        try:
            pois = load_region_pois(region, settings.data_dir, settings.poi_data_file)
        except POIDataError:
            return None
        for poi in pois:
            if poi.get("poi_id") == poi_id:
                return {**poi, "region": region}
        return None

    def lookup(poi_id: str) -> dict:
        region = poi_id.rsplit("_", 1)[0] if "_" in poi_id else ""
        if region.replace("_", "").isalnum():
            found = find(region, poi_id)
            if found is None:
                for path in sorted(settings.data_dir.glob("*_pois.json")):
                    other = path.name[: -len("_pois.json")]
                    if other != region and (found := find(other, poi_id)) is not None:
                        break
            if found is not None:
                return found
        store = fetched_store_getter() if fetched_store_getter is not None else None
        if store is not None:
            fetched = store.get_by_key(poi_id)
            if fetched is not None:
                normalized = normalize_fetched_poi_for_recommender(fetched, settings.data_dir)
                if normalized is not None:
                    return {**normalized, "region": normalized.get("region") or region}
        raise KeyError(poi_id)

    return lookup


def bind_planner_clock(planner, runtime) -> None:
    """The planner reads the runtime clock (Kerala time in Live, simulator time in Simulation): hard rule 0."""
    planner.clock = runtime.now


def create_app() -> FastAPI:
    settings = get_settings()
    configure_trace_store(settings.trace_buffer_size)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.monitor_loop.start()  # MONITOR_AUTORUN=false leaves it off
        app.state.n8n_sync.start()  # only when N8N_WEBHOOK_URL is set
        try:
            yield
        finally:
            app.state.n8n_sync.stop()
            app.state.monitor_loop.stop()

    app = FastAPI(
        title="Orbis Tour Planner",
        version="1.0.0",
        lifespan=lifespan,
    )
    repository, store_kind, store_warning = make_repository()
    # one store for request counters: Google Places, and the live traffic cap shared by Google and TomTom
    usage_store = make_place_store(store_kind, os.getenv("DATABASE_URL"))
    traffic_provider = make_provider(settings.traffic_provider, api_key=settings.google_maps_api_key,
                                     tomtom_api_key=settings.tomtom_api_key)
    if hasattr(traffic_provider, "allow"):
        traffic_provider.allow = DailyCap(usage_store, "traffic", _int_env("TRAFFIC_DAILY_CAP", 2000)).take
    app.state.store = {"kind": store_kind, "warning": store_warning}
    app.state.traffic_provider = traffic_provider
    app.state.planner = PlannerService(settings, repository, traffic_provider=traffic_provider)
    app.state.editor = EditService(app.state.planner)
    app.state.monitor = MonitorService(app.state.planner, make_monitor_store(store_kind, os.getenv("DATABASE_URL")))

    def _delay_proposal(itinerary_id: str, day: int, minutes: int, from_time: str, now=None):
        check_now = now or monitor_config.local_now()
        state = run_check(
            app.state.monitor,
            itinerary_id,
            check_now,
            delay={"day": day, "minutes": minutes, "from_time": from_time},
            dry_run=False,
        )
        return state.get("proposal")

    app.state.live = LiveService(
        app.state.planner,
        traffic_provider=traffic_provider,
        delay_fn=_delay_proposal,
        monitor=app.state.monitor,
    )
    app.state.runtime = RuntimeState.from_env(store=app.state.monitor.store)
    app.state.runtime.attach(app.state.monitor)
    bind_live(app.state.live, app.state.runtime)  # live tracking follows POST /api/mode (clock, positions, mode)
    bind_planner_clock(app.state.planner, app.state.runtime)  # hard rule 0: plans start no earlier than now
    set_runtime(app.state.runtime)
    app.state.monitor_loop = MonitorLoop(app.state.monitor, app.state.runtime)
    app.state.reminders = ReminderDispatcher(repository)
    app.state.push, app.state.push_reason = make_push_service()
    app.state.reminders.push = app.state.push
    def _after_step(now) -> None:
        app.state.reminders.dispatch(now, sim=app.state.runtime.is_sim)
        app.state.places.sweep_daily()  # delete Google content past the terms maximum

    app.state.monitor_loop.after_step = _after_step
    # backend -> n8n Cloud webhook every N8N_SYNC_MINUTES (outbound only, no tunnel); n8n replies with rain windows
    app.state.n8n_sync = N8nSync(app.state.monitor, app.state.monitor_loop, lambda: monitor_now(app.state.monitor))
    app.state.events = make_event_store(store_kind, os.getenv("DATABASE_URL"))
    app.state.signals = make_signal_store(
        store_kind,
        os.getenv("DATABASE_URL"),
        snapshot_path=settings.data_dir / "signals_snapshot.json",
    )
    app.state.planner.signal_store = app.state.signals
    # plans lean towards places past travellers kept visiting, away from ones they kept removing (learning/affinity.py);
    # the Gem Score reads the same refreshed place_stats rows
    app.state.planner.learned = LearnedPreferences(app.state.events)
    app.state.planner.place_stats_provider = app.state.planner.learned.rows
    app.state.places = PlaceDetailsService(
        _poi_lookup(settings, lambda: getattr(app.state, "fetched_pois", None)), usage_store,
        budget=Budget(make_ledger(store_kind, os.getenv("DATABASE_URL"))),
        google=GooglePlaces(key) if (key := (os.getenv("GOOGLE_PLACES_API_KEY") or "").strip()) else None,
        llm=make_llm(),
        wikidata=Wikidata() if (os.getenv("PLACES_WIKIDATA") or "on").strip().lower() != "off" else None,
    )
    # spec 11: plans read the stored place facts (no Google call), and a place Google reports closed for good becomes
    # a closure, so the monitor proposes removing it from plans (consent as before)
    app.state.planner.place_facts = app.state.places.planning

    def _closed_for_good(poi_id: str, status: str) -> None:
        region = app.state.places.base_lookup(poi_id)["region"]
        if any(c["poi_id"] == poi_id and c.get("source") == "google_places"
               for c in app.state.monitor.store.list_closures(region)):
            return
        now = monitor_config.local_now()
        app.state.monitor.add_closure(region, poi_id, now, now + timedelta(days=3650),
                                      "Google lists this place as permanently closed.", source="google_places")

    app.state.places.on_closed = _closed_for_good
    app.state.fetched_pois, _, app.state.fetched_pois_warning = make_fetched_poi_store_with_status(
        store_kind,
        os.getenv("DATABASE_URL"),
        data_dir=settings.data_dir,
    )
    app.state.planner.fetched_store = app.state.fetched_pois
    app.state.places_v3 = PlacesV3Service(
        data_dir=settings.data_dir,
        fetched_store=app.state.fetched_pois,
        signal_store=app.state.signals,
        event_store=app.state.events,
        use_db=(store_kind == "postgres"),
        facts_provider=app.state.places.facts,  # insights and /facts read the same merged place facts
    )
    app.state.groups = GroupService(app.state.planner, make_trip_store(store_kind, os.getenv("DATABASE_URL")))
    origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Content-Type", "Authorization"],
                       expose_headers=["X-Trace-Id"])
    app.add_middleware(TraceMiddleware)
    app.include_router(router)
    app.include_router(regions_router)
    app.include_router(discover_router)
    app.include_router(capabilities_router)
    app.include_router(monitor_router)
    app.include_router(providers_router)
    app.include_router(agent_router)
    app.include_router(groups_router)
    app.include_router(runtime_router)
    app.include_router(events_router)
    app.include_router(learning_router)
    app.include_router(reminders_router)
    app.include_router(push_router)
    app.include_router(places_v3_router)
    app.include_router(places_router)

    if not frontend_built(REPO_ROOT):  # with app/dist built, / serves the traveller app instead
        @app.get("/")
        def root():
            return {
                "message": "Tour Planner API is running"
            }

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "backend"}

    mount_frontends(app, REPO_ROOT)  # last: catch-all for /, /console/ and unknown /api paths
    return app


app = create_app()
