from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Callable, Optional

from .data import meta_from_scheduler_poi
from .evaluate import day_summary, evaluate_stop
from .models import Calendar, Forecast
from .schemas import ConditionsOut
from .weather import get_forecast

TIMEZONE_OFFSET = "+05:30"


@contextmanager
def _no_hook(name, input=None):
    yield SimpleNamespace(output=None, meta={})


def fetch_forecast(latitude: float, longitude: float, dates: list[date], *, today: date,
                   stage_hook: Optional[Callable] = None, **kwargs) -> Forecast:
    """get_forecast inside a `conditions.fetch` span (source per date and fallback notes in the span)."""

    hook = stage_hook or _no_hook

    with hook("conditions.fetch", {"dates": [d.isoformat() for d in dates]}) as span:
        forecast = get_forecast(latitude, longitude, dates, today=today, **kwargs)
        span.output = {"sources": {d.isoformat(): s for d, s in sorted(forecast.source_by_date.items())}}

        if forecast.notes:
            span.meta["fallback"] = True
            span.meta["notes"] = forecast.notes

    return forecast


def _hour_row(h) -> dict:
    return {
        "hour": h.at.hour,
        "pop": h.pop,
        "mm": h.mm,
        "code": h.code,
        "visibility_m": h.visibility_m,
        "temp_c": h.temp_c,
        "wind_kmh": h.wind_kmh,
    }


def build_itinerary_conditions(
    stored_itinerary,
    forecast: Forecast,
    calendar: Calendar,
    *,
    defaults: Optional[dict] = None,
    metas: Optional[dict[str, dict]] = None,
    now: Optional[datetime] = None,
    stage_hook: Optional[Callable] = None,
) -> dict:
    """The GET /api/itineraries/{id}/conditions payload (V1_API_AND_DATA 2.5) for a stored itinerary.

    `metas` (poi_id -> poi_meta) carry the condition data; stops without one are described from the scheduler
    POI plus the category defaults (all 'estimate').
    """

    hook = stage_hook or _no_hook
    itinerary = stored_itinerary.itinerary
    metas = dict(metas or {})
    defaults = defaults or {"categories": {}}

    with hook("conditions.evaluate", {"days": len(itinerary.daily_routes)}) as span:
        days, stops = [], []

        for day_number, route in sorted(itinerary.daily_routes.items()):
            day_date: date = itinerary.trip_request.start_date + timedelta(days=day_number - 1)
            days.append({
                "day": day_number,
                "date": day_date.isoformat(),
                "summary": day_summary(forecast, day_date),
                "source": forecast.source_for(day_date),
                "hours": [_hour_row(h) for h in forecast.for_date(day_date)],
            })

            for visit in route.visits:
                meta = metas.get(visit.poi.id)

                if meta is None:
                    meta = meta_from_scheduler_poi(visit.poi, defaults)
                    metas[visit.poi.id] = meta

                result = evaluate_stop(meta, visit.arrival_time, visit.departure_time, forecast, calendar)
                stops.append({
                    "poi_id": visit.poi.id,
                    "day": day_number,
                    "status": result.status,
                    "opens": result.opens,
                    "closes": result.closes,
                    "fit": result.fit,
                    "flags": result.flags,
                    "queue_minutes": result.queue_minutes,
                })

        span.output = {
            "stops": len(stops),
            "flagged": sum(1 for s in stops if s["flags"]),
            "not_open": sum(1 for s in stops if s["status"] in ("closed", "seasonal_closure")),
        }

    payload = {
        "generated_at": (now or datetime.now()).replace(microsecond=0).isoformat() + TIMEZONE_OFFSET,
        "sources": {"weather": forecast.label(), "closures": "curated+manual"},
        "notes": list(forecast.notes),
        "days": days,
        "stops": stops,
    }

    return ConditionsOut.model_validate(payload).model_dump()
