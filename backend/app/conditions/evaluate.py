from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Callable, Optional

from ..scheduling.models import WeatherCondition
from . import config
from .data import seasonal_closure_on
from .models import Calendar, ConditionFlag, Forecast, HourForecast, StopConditions
from .weather import flag_source

WEEKEND = {5, 6}


def _t(hhmm: str) -> time:
    return datetime.strptime(hhmm, "%H:%M").time()


def _minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def rain_risk(hour: HourForecast) -> Optional[str]:
    """'high' when the amount crosses the threshold, 'medium' when only the probability does, else None."""

    wet = hour.mm is not None and hour.mm >= config.RAIN_MM_THRESHOLD
    likely = hour.pop is not None and hour.pop / 100 >= config.RAIN_POP_THRESHOLD

    if wet:
        return "high"

    return "medium" if likely else None


def fog_risk(hour: HourForecast) -> bool:
    return hour.visibility_m is not None and hour.visibility_m < config.FOG_VISIBILITY_M


def _overlapping(forecast: Forecast, start: datetime, end: datetime) -> list[HourForecast]:
    return [h for h in forecast.hours if h.at < end and start < h.at + timedelta(hours=1)]


def _day_kind(day: date, calendar: Calendar) -> set[str]:
    kinds = {"all", config.WEEKDAYS[day.weekday()]}
    kinds.add("weekend" if day.weekday() in WEEKEND else "weekday")

    if calendar.holiday(day) or calendar.vacation(day):
        kinds |= {"holiday", "weekend"}

    return kinds


def crowd_level(poi_meta: dict, at: datetime, calendar: Calendar) -> Optional[dict]:
    """The busiest crowd window covering `at` ({level, from, to, days, source}), or None (no data)."""

    kinds = _day_kind(at.date(), calendar)
    best = None

    for entry in poi_meta.get("crowd_profile", []):
        days = set(str(entry["days"]).split(","))

        if not days & kinds:
            continue

        if not _t(entry["from"]) <= at.time() < _t(entry["to"]):
            continue

        if best is None or config.CROWD_ORDER[entry["level"]] > config.CROWD_ORDER[best["level"]]:
            best = entry

    holiday = calendar.holiday(at.date())

    if best is not None and holiday and holiday.get("crowd_level") == "high" and best["level"] != "low":
        best = {**best, "level": "high"}

    return best


def _windows_for(poi_meta: dict, day: date) -> list[tuple[time, time]]:
    return [(_t(a), _t(b)) for a, b in poi_meta["opening_hours"].get(config.WEEKDAYS[day.weekday()], [])]


def _manual_closure(poi_meta: dict, start: datetime, end: datetime) -> Optional[dict]:
    for closure in poi_meta.get("closures", []):
        lo = closure["from_ts"] if isinstance(closure["from_ts"], datetime) else datetime.fromisoformat(closure["from_ts"])
        hi = closure["to_ts"] if isinstance(closure["to_ts"], datetime) else datetime.fromisoformat(closure["to_ts"])

        if start < hi.replace(tzinfo=None) and lo.replace(tzinfo=None) < end:
            return closure

    return None


def _crowd_detail(entry: dict) -> str:
    days = {"all": "every day", "weekday": "on weekdays", "weekend": "on weekends", "holiday": "on holidays"}
    when = days.get(entry["days"], f"on {entry['days']}")
    prefix = "Usually busy" if entry["level"] == "high" else ("Usually quiet" if entry["level"] == "low" else "Usually moderate")
    suffix = " (estimate)" if entry.get("source") == "estimate" else ""
    return f"{prefix} {entry['from'][:2].lstrip('0') or '0'}-{entry['to'][:2].lstrip('0') or '0'} {when}{suffix}"


def evaluate_stop(poi_meta: dict, start: datetime, end: datetime, forecast: Forecast, calendar: Calendar) -> StopConditions:
    """Open/closed, season, crowd and weather for one stop at [start, end); every flag carries its source."""

    day = start.date()
    sources = poi_meta.get("sources", {})
    hours_source = sources.get("opening_hours", "estimate")
    flags: list[ConditionFlag] = []
    windows = _windows_for(poi_meta, day)
    window = next((w for w in windows if w[0] <= start.time() < w[1]), None)
    opens = (window or (windows[0] if windows else (None, None)))[0]
    closes = (window or (windows[-1] if windows else (None, None)))[1]
    fit = 1.0

    seasonal = seasonal_closure_on(poi_meta, day)
    manual = _manual_closure(poi_meta, start, end)

    if seasonal:
        status = "seasonal_closure"
        flags.append(ConditionFlag("seasonal_closure", "high", f"Closed {seasonal['from']} to {seasonal['to']}: {seasonal.get('reason', '')}".strip(": "), seasonal["source"]))
    elif manual:
        status = "closed"
        flags.append(ConditionFlag("closed", "high", manual.get("reason") or "Closed (reported)", manual.get("source", "manual")))
    elif window is None or _minutes(end.time()) > _minutes(window[1]) or end.date() != day:
        status = "closed"
    elif _minutes(window[1]) - _minutes(end.time()) <= config.CLOSES_SOON_MINUTES:
        status = "closes_soon"
        fit *= config.FIT_CLOSES_SOON
    else:
        status = "open"

    if status in ("closed", "seasonal_closure"):
        fit = 0.0

    month = day.month

    if month in poi_meta.get("avoid_months", []):
        flags.append(ConditionFlag("off_season", "medium", "Off-season this month", sources.get("avoid_months", "estimate")))
        fit *= config.FIT_OFF_SEASON

    crowd = crowd_level(poi_meta, start, calendar)
    queue = 0

    if crowd is not None:
        code = {"high": "peak", "low": "quiet"}.get(crowd["level"])

        if code:
            flags.append(ConditionFlag(code, crowd["level"], _crowd_detail(crowd), crowd.get("source", "estimate")))

        queue_table = poi_meta.get("queue_minutes") or {}
        queue = int(queue_table.get(crowd["level"], 0) or 0)

        if crowd["level"] == "high" and queue > 0:
            flags.append(ConditionFlag("queue", "high", f"About {queue} min queue", queue_table.get("source", sources.get("queue_minutes", "estimate"))))

        fit *= min(1.0, config.CROWD_FACTORS[crowd["level"]])

    holiday = calendar.holiday(day)

    if holiday and holiday.get("crowd_level", "high") != "low":
        flags.append(ConditionFlag("holiday_crowd", holiday.get("crowd_level", "high"), f"{holiday['name']}: expect crowds", holiday.get("source", calendar.source)))

    hours = _overlapping(forecast, start, end)
    weather_source = flag_source(forecast.source_for(day))
    typical = " (typical for this month)" if weather_source == "climatology" else ""

    if poi_meta.get("outdoor") and not poi_meta.get("indoor") and poi_meta.get("rain") != "prefer":
        risks = [r for r in (rain_risk(h) for h in hours) if r]

        if risks:
            level = "high" if "high" in risks else "medium"
            wet = [h for h in hours if rain_risk(h)]
            detail = f"Rain likely {wet[0].at:%H:%M}-{(wet[-1].at + timedelta(hours=1)):%H:%M}{typical}"
            flags.append(ConditionFlag("rain_risk", level, detail, weather_source))
            fit *= config.FIT_RAIN[level]

    if poi_meta.get("fog_sensitive"):
        foggy = [h for h in hours if fog_risk(h)]

        if foggy:
            flags.append(ConditionFlag("fog_risk", "high", f"Low visibility until {(foggy[-1].at + timedelta(hours=1)):%H:%M}{typical}", weather_source))
            fit *= config.FIT_FOG

    return StopConditions(
        status=status,
        opens=opens.strftime("%H:%M") if opens else None,
        closes=closes.strftime("%H:%M") if closes else None,
        fit=round(max(0.0, min(1.0, fit)), 3),
        flags=[f.as_dict() for f in flags],
        queue_minutes=queue,
    )


def time_multiplier(poi_meta: dict, arrival: datetime, calendar: Calendar) -> float:
    """Reward multiplier for visiting at `arrival`: crowd factor x off-season factor; 1.0 without data."""

    factor = 1.0
    crowd = crowd_level(poi_meta, arrival, calendar)

    if crowd is not None:
        factor *= config.CROWD_FACTORS[crowd["level"]]

    if arrival.month in poi_meta.get("avoid_months", []):
        factor *= config.OFF_SEASON_FACTOR

    return factor


def scoring_multiplier(metas: dict[str, dict], calendar: Calendar) -> Callable:
    """Adapter for ScoringConfig(time_multiplier=...): (scheduler POI, arrival) -> float."""

    def hook(poi, arrival: datetime) -> float:
        meta = metas.get(poi.id)
        return 1.0 if meta is None else time_multiplier(meta, arrival, calendar)

    return hook


def _hour_condition(hour: HourForecast) -> Optional[WeatherCondition]:
    if hour.code is not None and hour.code >= 95:
        return WeatherCondition.STORM

    risk = rain_risk(hour)

    if risk is None:
        return None

    heavy = (hour.mm is not None and hour.mm >= config.HEAVY_RAIN_MM) or hour.code in (65, 67, 82)
    return WeatherCondition.HEAVY_RAIN if heavy else WeatherCondition.RAIN


def weather_windows(forecast: Forecast, day: date) -> list[tuple[time, time, WeatherCondition]]:
    """Contiguous rain/storm hours of `day` as scheduler windows. Fog has no WeatherCondition; it stays a flag."""

    windows: list[list] = []

    for hour in sorted(forecast.for_date(day), key=lambda h: h.at):
        condition = _hour_condition(hour)

        if condition is None:
            continue

        start = hour.at.time()
        end = time(hour.at.hour + 1, 0) if hour.at.hour < 23 else time(23, 59)

        if windows and windows[-1][1] == start and windows[-1][2] == condition:
            windows[-1][1] = end
        else:
            windows.append([start, end, condition])

    return [tuple(w) for w in windows]


def day_summary(forecast: Forecast, day: date) -> str:
    hours = [h for h in forecast.for_date(day) if 6 <= h.at.hour < 20]
    typical = " (typical for this month)" if forecast.source_for(day) == "climatology" else ""

    if not hours:
        return "No weather data"

    parts = []
    wet = [w for w in weather_windows(forecast, day) if w[1] > time(6, 0) and w[0] < time(20, 0)]

    if not wet:
        parts.append("Dry all day")
    else:
        parts.append(", ".join(f"rain likely {a:%H:%M}-{b:%H:%M}" for a, b, _ in wet).capitalize())

    foggy = [h for h in hours if fog_risk(h)]

    if foggy:
        parts.append(f"fog until {(foggy[-1].at + timedelta(hours=1)):%H:%M}")

    return "; ".join(parts) + typical
