import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from agentic_ai.app.routes import router as agent_router

from .api.providers import router as providers_router
from .api.routes import router
from .capabilities import router as capabilities_router
from .groups.routes import router as groups_router
from .groups.service import GroupService
from .groups.store import make_trip_store
from .monitor.routes import router as monitor_router
from .monitor.service import MonitorService
from .monitor.store import make_monitor_store
from .config import REPO_ROOT, get_settings
from .observability import TraceMiddleware, configure_trace_store
from .services.editing import EditService
from .services.pg_store import make_repository
from .services.planner import PlannerService
from .static_serving import frontend_built, mount_frontends

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_trace_store(settings.trace_buffer_size)

    app = FastAPI(
        title="Orbis Tour Planner",
        version="1.0.0",
    )
    repository, store_kind, store_warning = make_repository()
    app.state.store = {"kind": store_kind, "warning": store_warning}
    app.state.planner = PlannerService(settings, repository)
    app.state.editor = EditService(app.state.planner)
    app.state.monitor = MonitorService(app.state.planner, make_monitor_store(store_kind, os.getenv("DATABASE_URL")))
    app.state.groups = GroupService(app.state.planner, make_trip_store(store_kind, os.getenv("DATABASE_URL")))
    origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Content-Type", "Authorization"],
                       expose_headers=["X-Trace-Id"])
    app.add_middleware(TraceMiddleware)
    app.include_router(router)
    app.include_router(monitor_router)
    app.include_router(providers_router)
    app.include_router(agent_router)
    app.include_router(groups_router)
    app.include_router(capabilities_router)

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
