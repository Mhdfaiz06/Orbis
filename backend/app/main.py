import logging

from fastapi import FastAPI

from .api.routes import router
from .config import get_settings
from .observability import configure_trace_store
from .services.itinerary_store import InMemoryItineraryRepository
from .services.planner import PlannerService

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_trace_store(settings.trace_buffer_size)

    app = FastAPI(
        title="Orbis Tour Planner",
        version="1.0.0",
    )
    app.state.planner = PlannerService(settings, InMemoryItineraryRepository())
    app.include_router(router)

    @app.get("/")
    def root():
        return {
            "message": "Tour Planner API is running"
        }

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "backend"}

    return app


app = create_app()
