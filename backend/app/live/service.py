"""Live position tracking, ETA / delay monitoring, and observed leg-time emission."""

from __future__ import annotations

import inspect
import logging
import math
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

from ..scheduling.models import TravelMode, Visit, VisitStatus
from ..scheduling.travel import estimate_travel_time
from ..traffic.ports import (
    Clock,
    EventSink,
    InMemoryPositions,
    ListEventSink,
    Positions,
    SystemClock,
)
from ..traffic.providers import OsrmProvider

logger = logging.getLogger(__name__)

STOP_RADIUS_M = 80.0
OFF_ROUTE_M = 1000.0
EARTH_RADIUS_M = 6371000.0
ARRIVAL_DWELL_SECONDS = 60.0
DELAY_THRESHOLD_MINUTES = 15
DELAY_SUSTAINED_SECONDS = 600.0
DELAY_COOLDOWN_SECONDS = 2700.0
MIN_LEG_MINUTES = 2.0
MAX_LEG_OSRM_FACTOR = 5.0
HAVERSINE_ROAD_FACTOR = 1.4

_DONE_STATUSES = (
    VisitStatus.COMPLETED,
    VisitStatus.SKIPPED,
    VisitStatus.CANCELLED,
    VisitStatus.REMOVED,
)


class LiveSimConflictError(RuntimeError):
    """Raised when a Live-only endpoint is called while runtime_mode == 'sim'."""

    def __init__(self, message: str = "This only works in Live mode.") -> None:
        super().__init__(message)


def _lat_lon(point: Any) -> tuple[float, float]:
    if isinstance(point, (tuple, list)) and len(point) >= 2:
        return float(point[0]), float(point[1])
    if hasattr(point, "lat") and hasattr(point, "lon"):
        return float(point.lat), float(point.lon)
    if hasattr(point, "latitude") and hasattr(point, "longitude"):
        return float(point.latitude), float(point.longitude)
    raise TypeError(f"Unsupported coordinate object: {type(point)!r}")


def haversine_m(a: Any, b: Any) -> float:
    """Great-circle distance in metres between two `(lat, lon)` points."""
    lat1, lon1 = _lat_lon(a)
    lat2, lon2 = _lat_lon(b)
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    sin_dphi = math.sin(dphi / 2.0)
    sin_dlambda = math.sin(dlambda / 2.0)
    h = sin_dphi * sin_dphi + math.cos(phi1) * math.cos(phi2) * sin_dlambda * sin_dlambda
    return EARTH_RADIUS_M * 2.0 * math.atan2(math.sqrt(h), math.sqrt(max(0.0, 1.0 - h)))


def point_to_polyline_m(point: Any, geometry: Any) -> float:
    """Minimum distance in metres from `(lat, lon)` to a GeoJSON LineString or `[lon, lat]` list."""
    p_lat, p_lon = _lat_lon(point)
    if isinstance(geometry, dict):
        coords = geometry.get("coordinates") or []
    else:
        coords = geometry or []

    if not coords:
        return math.inf
    if len(coords) == 1:
        lon, lat = coords[0][0], coords[0][1]
        return haversine_m((p_lat, p_lon), (lat, lon))

    deg_lat_m = EARTH_RADIUS_M * math.pi / 180.0
    deg_lon_m = deg_lat_m * math.cos(math.radians(p_lat))
    best = math.inf

    for i in range(len(coords) - 1):
        lon1, lat1 = float(coords[i][0]), float(coords[i][1])
        lon2, lat2 = float(coords[i + 1][0]), float(coords[i + 1][1])
        x1, y1 = (lon1 - p_lon) * deg_lon_m, (lat1 - p_lat) * deg_lat_m
        x2, y2 = (lon2 - p_lon) * deg_lon_m, (lat2 - p_lat) * deg_lat_m
        dx, dy = x2 - x1, y2 - y1
        denom = dx * dx + dy * dy
        t = 0.0 if denom == 0.0 else max(0.0, min(1.0, -(x1 * dx + y1 * dy) / denom))
        dist = math.hypot(x1 + t * dx, y1 + t * dy)
        if dist < best:
            best = dist

    return best


def _parse_ts(value: Optional[datetime | str], fallback: datetime) -> datetime:
    if value is None:
        dt = fallback
    elif isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1]
        dt = datetime.fromisoformat(raw)
    else:
        raise TypeError(f"Unsupported timestamp: {type(value)!r}")
    return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt


@dataclass
class _TripTracker:
    # Delay tracking
    late_since: Optional[datetime] = None
    last_proposal_at: Optional[datetime] = None
    pending_proposal_id: Optional[str] = None
    # Leg observation tracking (60s dwell rule)
    candidate_stop_id: Optional[str] = None
    candidate_since: Optional[datetime] = None
    arrived_stop_id: Optional[str] = None
    visited_poi_ids: set[str] = field(default_factory=set)
    departed_from_poi: Optional[str] = None
    depart_ts: Optional[datetime] = None
    last_ingested: Optional[tuple[datetime, float, float]] = None


class LiveService:
    """Tracks live traveller positions, computes ETA/lateness, and emits observed leg times."""

    def __init__(
        self,
        planner,
        traffic_provider=None,
        clock: Optional[Clock] = None,
        positions: Optional[Positions] = None,
        event_sink: Optional[EventSink] = None,
        runtime_mode: Optional[str] = None,
        delay_fn: Optional[Callable[..., Any]] = None,
        monitor: Optional[Any] = None,
    ) -> None:
        self.planner = planner
        self.traffic_provider = traffic_provider or OsrmProvider()
        self.clock: Clock = clock or SystemClock()
        self.positions: Positions = positions or InMemoryPositions()
        self.event_sink: EventSink = event_sink or ListEventSink()
        self._explicit_runtime_mode = runtime_mode.strip().lower() if runtime_mode is not None else None
        self.delay_fn = delay_fn
        self.monitor = monitor
        self._positions_fallback: dict[str, dict] = {}
        self._trackers: dict[str, _TripTracker] = {}

    @property
    def runtime_mode(self) -> str:
        if self._explicit_runtime_mode is not None:
            return self._explicit_runtime_mode
        env_mode = os.getenv("RUNTIME_MODE")
        if env_mode is not None and env_mode.strip():
            return env_mode.strip().lower()
        settings = getattr(self.planner, "settings", None)
        return str(getattr(settings, "runtime_mode", "live")).strip().lower()

    @runtime_mode.setter
    def runtime_mode(self, value: str) -> None:
        self._explicit_runtime_mode = value.strip().lower()

    def _tracker(self, itinerary_id: str) -> _TripTracker:
        tracker = self._trackers.get(itinerary_id)
        if tracker is None:
            tracker = _TripTracker()
            self._trackers[itinerary_id] = tracker
        return tracker

    def record_position(
        self,
        itinerary_id: str,
        lat: float,
        lon: float,
        ts: Optional[datetime | str] = None,
        speed_kmh: Optional[float] = None,
    ) -> dict:
        """Store the latest position in Live mode and return the updated live state."""
        if self.runtime_mode == "sim":
            raise LiveSimConflictError("This only works in Live mode.")

        stored = self.planner.repository.get(itinerary_id)
        now = _parse_ts(ts, self.clock.now())
        pos = {
            "lat": float(lat),
            "lon": float(lon),
            "ts": now,
            "speed_kmh": float(speed_kmh) if speed_kmh is not None else None,
        }
        if hasattr(self.positions, "put"):
            self.positions.put(itinerary_id, pos)
        else:
            self._positions_fallback[itinerary_id] = pos

        return self._evaluate(itinerary_id, stored, pos, process_events=True)

    def get_live_state(self, itinerary_id: str) -> dict:
        """Return the latest 8-field live state for `itinerary_id`."""
        stored = self.planner.repository.get(itinerary_id)
        pos = self.positions.latest(itinerary_id) if self.positions is not None else None
        if pos is None and self.runtime_mode != "sim":
            pos = self._positions_fallback.get(itinerary_id)

        process_events = False
        if pos is not None and self.runtime_mode == "sim":
            now = _parse_ts(pos.get("ts"), self.clock.now())
            sig = (now, float(pos["lat"]), float(pos["lon"]))
            if self._tracker(itinerary_id).last_ingested != sig:
                process_events = True

        return self._evaluate(itinerary_id, stored, pos, process_events=process_events)

    def _evaluate(
        self,
        itinerary_id: str,
        stored,
        pos: Optional[dict],
        *,
        process_events: bool,
    ) -> dict:
        tracker = self._tracker(itinerary_id)
        self._refresh_pending_proposal(tracker)

        itinerary = stored.itinerary
        request = itinerary.trip_request
        days_sorted = sorted(itinerary.daily_routes.keys())
        now = _parse_ts(pos.get("ts") if pos else None, self.clock.now())

        if not days_sorted:
            return self._response(itinerary_id, 1, "finished", None, None, 0, None, tracker.pending_proposal_id)

        start_date = request.start_date
        last_date = start_date + timedelta(days=days_sorted[-1] - 1)

        if now.date() < start_date:
            first_day = days_sorted[0]
            first_visits = itinerary.daily_routes[first_day].visits
            next_id = first_visits[0].poi.id if first_visits else None
            return self._response(
                itinerary_id, first_day, "before_start", None, next_id, 0, None, tracker.pending_proposal_id
            )

        if now.date() > last_date:
            return self._response(
                itinerary_id, days_sorted[-1], "finished", None, None, 0, None, tracker.pending_proposal_id
            )

        day = self._day_for_date(start_date, days_sorted, now.date())
        if day is None:
            closest = min(days_sorted, key=lambda d: abs((start_date + timedelta(days=d - 1) - now.date()).days))
            return self._response(
                itinerary_id, closest, "between_days", None, None, 0, None, tracker.pending_proposal_id
            )

        route = itinerary.daily_routes[day]
        day_date = start_date + timedelta(days=day - 1)
        day_start = datetime.combine(day_date, request.daily_start_time)
        day_end = datetime.combine(day_date, request.daily_end_time)

        if pos is None:
            if day == days_sorted[0] and now < day_start:
                status = "before_start"
            elif now < day_start:
                status = "between_days"
            elif now >= day_end:
                status = "finished" if day == days_sorted[-1] else "between_days"
            else:
                status = "before_start" if day == days_sorted[0] else "between_stops"
            next_v = self._pick_next_visit(route.visits, None, tracker, now, None) if status in ("before_start", "between_stops") else None
            return self._response(
                itinerary_id,
                day,
                status,
                None,
                next_v.poi.id if next_v else None,
                0,
                None,
                tracker.pending_proposal_id,
            )

        lat, lon = float(pos["lat"]), float(pos["lon"])
        pos_ll = (lat, lon)
        speed_kmh = pos.get("speed_kmh")

        near_idx, near_visit = self._nearest_stop_within_radius(route.visits, pos_ll)

        if process_events:
            tracker.last_ingested = (now, lat, lon)
            self._update_leg_observation(stored, day, near_visit, now, tracker)

        # Before daily_start_time: if not standing at a stop, report before_start (day 1) or between_days.
        if near_visit is None and now < day_start:
            status = "before_start" if day == days_sorted[0] else "between_days"
            next_v = route.visits[0] if (status == "before_start" and route.visits) else None
            return self._response(
                itinerary_id,
                day,
                status,
                None,
                next_v.poi.id if next_v else None,
                0,
                None,
                tracker.pending_proposal_id,
            )

        # All stops done and traveller is no longer at a stop.
        all_done = bool(route.visits) and all(
            v.status in _DONE_STATUSES or v.poi.id in tracker.visited_poi_ids for v in route.visits
        )
        if near_visit is None and (all_done or now >= day_end):
            if day == days_sorted[-1]:
                return self._response(
                    itinerary_id, day, "finished", None, None, 0, None, tracker.pending_proposal_id
                )
            return self._response(
                itinerary_id, day, "between_days", None, None, 0, None, tracker.pending_proposal_id
            )

        if near_visit is not None and near_idx is not None:
            status = "at_stop"
            current_poi_id = near_visit.poi.id
            next_visit = self._next_after_index(route.visits, near_idx)
            prev_poi_id = near_visit.poi.id
            prev_ll = (near_visit.poi.location.latitude, near_visit.poi.location.longitude)
        else:
            current_poi_id = None
            next_visit = self._pick_next_visit(route.visits, pos_ll, tracker, now, stored.start)
            prev_poi_id, prev_ll = self._previous_anchor(route.visits, next_visit, stored.start)
            if self._is_off_route(pos_ll, route.visits, stored.day_routes.get(day)):
                status = "off_route"
            elif speed_kmh is not None and float(speed_kmh) > 1.0:
                status = "travelling"
            else:
                status = "between_stops"

        next_poi_id = next_visit.poi.id if next_visit else None
        eta_next: Optional[str] = None
        minutes_behind = 0

        if next_visit is not None:
            eta_dt = self._compute_eta(
                stored,
                pos_ll,
                next_visit,
                now,
                prev_poi_id=prev_poi_id,
                prev_ll=prev_ll,
                at_prev_stop=(near_visit is not None),
            )
            eta_next = eta_dt.strftime("%H:%M")
            diff_min = int(round((eta_dt - next_visit.arrival_time).total_seconds() / 60.0))
            minutes_behind = max(0, diff_min)

        if process_events:
            delay_from = now
            if next_visit is not None and now >= next_visit.arrival_time:
                day_midnight = datetime.combine(now.date(), datetime.min.time())
                delay_from = max(day_midnight, next_visit.arrival_time - timedelta(minutes=1))
            self._check_delay_proposal(itinerary_id, day, minutes_behind, now, delay_from, tracker)

        return self._response(
            itinerary_id,
            day,
            status,
            current_poi_id,
            next_poi_id,
            minutes_behind,
            eta_next,
            tracker.pending_proposal_id,
        )

    @staticmethod
    def _response(
        itinerary_id: str,
        day: int,
        status: str,
        current_poi_id: Optional[str],
        next_poi_id: Optional[str],
        minutes_behind: int,
        eta_next: Optional[str],
        pending_proposal_id: Optional[str],
    ) -> dict:
        return {
            "itinerary_id": itinerary_id,
            "day": day,
            "status": status,
            "current_poi_id": current_poi_id,
            "next_poi_id": next_poi_id,
            "minutes_behind": minutes_behind,
            "eta_next": eta_next,
            "pending_proposal_id": pending_proposal_id,
        }

    @staticmethod
    def _day_for_date(start_date, days_sorted: list[int], target_date) -> Optional[int]:
        for d in days_sorted:
            if start_date + timedelta(days=d - 1) == target_date:
                return d
        return None

    @staticmethod
    def _nearest_stop_within_radius(
        visits: list[Visit], pos_ll: tuple[float, float]
    ) -> tuple[Optional[int], Optional[Visit]]:
        best_idx: Optional[int] = None
        best_dist = math.inf
        for idx, visit in enumerate(visits):
            if visit.status in _DONE_STATUSES:
                continue
            dist = haversine_m(pos_ll, (visit.poi.location.latitude, visit.poi.location.longitude))
            if dist <= STOP_RADIUS_M and dist < best_dist:
                best_dist = dist
                best_idx = idx
        if best_idx is not None:
            return best_idx, visits[best_idx]
        return None, None

    @staticmethod
    def _next_after_index(visits: list[Visit], idx: int) -> Optional[Visit]:
        for v in visits[idx + 1 :]:
            if v.status not in _DONE_STATUSES:
                return v
        return None

    @staticmethod
    def _pick_next_visit(
        visits: list[Visit],
        pos_ll: Optional[tuple[float, float]],
        tracker: _TripTracker,
        now: datetime,
        start_point,
    ) -> Optional[Visit]:
        if tracker.last_ingested and tracker.arrived_stop_id:
            for idx, v in enumerate(visits):
                if v.poi.id == tracker.arrived_stop_id:
                    after = LiveService._next_after_index(visits, idx)
                    if after is not None:
                        return after

        remaining = [
            v for v in visits if v.status not in _DONE_STATUSES and v.poi.id not in tracker.visited_poi_ids
        ]
        if not remaining:
            return None

        for idx, v in enumerate(remaining):
            if v.departure_time > now:
                return v

        return remaining[-1]

    @staticmethod
    def _previous_anchor(
        visits: list[Visit],
        next_visit: Optional[Visit],
        start_point,
    ) -> tuple[Optional[str], Optional[tuple[float, float]]]:
        if next_visit is None:
            return None, None
        for idx, v in enumerate(visits):
            if v.poi.id == next_visit.poi.id:
                if idx > 0:
                    prev = visits[idx - 1]
                    return prev.poi.id, (prev.poi.location.latitude, prev.poi.location.longitude)
                if start_point is not None:
                    return start_point.id, (start_point.lat, start_point.lon)
                return None, None
        return None, None

    @staticmethod
    def _is_off_route(pos_ll: tuple[float, float], visits: list[Visit], day_route) -> bool:
        if not visits:
            return False
        min_stop = min(
            haversine_m(pos_ll, (v.poi.location.latitude, v.poi.location.longitude))
            for v in visits
        )
        if min_stop <= OFF_ROUTE_M:
            return False
        if day_route is not None and getattr(day_route, "geometry", None):
            line_dist = point_to_polyline_m(pos_ll, day_route.geometry)
            if line_dist <= OFF_ROUTE_M:
                return False
        return True

    def _compute_eta(
        self,
        stored,
        pos_ll: tuple[float, float],
        next_visit: Visit,
        now: datetime,
        *,
        prev_poi_id: Optional[str],
        prev_ll: Optional[tuple[float, float]],
        at_prev_stop: bool,
    ) -> datetime:
        next_ll = (next_visit.poi.location.latitude, next_visit.poi.location.longitude)
        travel_mode = stored.itinerary.trip_request.travel_mode
        base_minutes = self._estimate_base_minutes(
            stored,
            pos_ll,
            next_visit.poi.id,
            next_ll,
            travel_mode,
            prev_poi_id=prev_poi_id,
            prev_ll=prev_ll,
            at_prev_stop=at_prev_stop,
        )
        adjusted = self.traffic_provider.minutes(pos_ll, next_ll, now, float(base_minutes))
        return now + timedelta(minutes=int(round(max(0.0, float(adjusted)))))

    @staticmethod
    def _matrix_minutes(stored, from_id: str, to_id: str) -> Optional[float]:
        info = stored.travel_matrix.get((from_id, to_id))
        if info is None:
            return None
        if isinstance(info, dict):
            return float(info["travel_time_minutes"])
        return float(info.travel_time_minutes)

    def _estimate_base_minutes(
        self,
        stored,
        pos_ll: tuple[float, float],
        next_id: str,
        next_ll: tuple[float, float],
        travel_mode: TravelMode,
        *,
        prev_poi_id: Optional[str],
        prev_ll: Optional[tuple[float, float]],
        at_prev_stop: bool,
    ) -> float:
        rem_m = haversine_m(pos_ll, next_ll)
        if prev_poi_id is not None:
            mat_mins = self._matrix_minutes(stored, prev_poi_id, next_id)
            if mat_mins is not None:
                if at_prev_stop:
                    return mat_mins
                if prev_ll is not None:
                    total_m = haversine_m(prev_ll, next_ll)
                    if total_m > 1.0 and rem_m <= total_m * 1.5:
                        return mat_mins * (rem_m / total_m)

        km = (rem_m / 1000.0) * HAVERSINE_ROAD_FACTOR
        return float(estimate_travel_time(km, travel_mode))

    def _osrm_leg_minutes(self, stored, day: int, from_poi: str, to_poi: str) -> float:
        day_route = stored.day_routes.get(day)
        if day_route is not None:
            for leg in getattr(day_route, "legs", []) or []:
                if leg.get("from_poi_id") == from_poi and leg.get("to_poi_id") == to_poi:
                    raw = leg.get("base_minutes", leg.get("minutes"))
                    if raw is not None:
                        return float(raw)

        mat_mins = self._matrix_minutes(stored, from_poi, to_poi)
        if mat_mins is not None:
            return mat_mins

        coords = {
            v.poi.id: (v.poi.location.latitude, v.poi.location.longitude)
            for r in stored.itinerary.daily_routes.values()
            for v in r.visits
        }
        if from_poi in coords and to_poi in coords:
            km = (haversine_m(coords[from_poi], coords[to_poi]) / 1000.0) * HAVERSINE_ROAD_FACTOR
            return float(estimate_travel_time(km, stored.itinerary.trip_request.travel_mode))
        return 0.0

    def _update_leg_observation(
        self,
        stored,
        day: int,
        near_visit: Optional[Visit],
        now: datetime,
        tracker: _TripTracker,
    ) -> None:
        if near_visit is None:
            tracker.candidate_stop_id = None
            tracker.candidate_since = None
            if tracker.arrived_stop_id is not None and tracker.departed_from_poi is None:
                tracker.departed_from_poi = tracker.arrived_stop_id
                tracker.depart_ts = now
            return

        poi_id = near_visit.poi.id
        if tracker.candidate_stop_id != poi_id:
            tracker.candidate_stop_id = poi_id
            tracker.candidate_since = now
            return

        if tracker.candidate_since is None:
            tracker.candidate_since = now
            return

        if (now - tracker.candidate_since).total_seconds() < ARRIVAL_DWELL_SECONDS:
            return

        # 60-second arrival rule satisfied at poi_id.
        if tracker.arrived_stop_id == poi_id:
            tracker.departed_from_poi = None
            tracker.depart_ts = None
            tracker.visited_poi_ids.add(poi_id)
            return

        if (
            tracker.departed_from_poi is not None
            and tracker.departed_from_poi != poi_id
            and tracker.depart_ts is not None
        ):
            actual_minutes = (tracker.candidate_since - tracker.depart_ts).total_seconds() / 60.0
            osrm_minutes = self._osrm_leg_minutes(stored, day, tracker.departed_from_poi, poi_id)
            too_short = actual_minutes < MIN_LEG_MINUTES
            too_long = osrm_minutes > 0 and actual_minutes > MAX_LEG_OSRM_FACTOR * osrm_minutes
            if not too_short and not too_long:
                self.event_sink.record(
                    {
                        "from_poi": tracker.departed_from_poi,
                        "to_poi": poi_id,
                        "depart_ts": tracker.depart_ts.replace(microsecond=0).isoformat(),
                        "minutes": round(actual_minutes, 2),
                        "osrm_minutes": osrm_minutes,
                        "simulated": self.runtime_mode == "sim",
                    }
                )

        tracker.arrived_stop_id = poi_id
        tracker.visited_poi_ids.add(poi_id)
        tracker.departed_from_poi = None
        tracker.depart_ts = None

    def _refresh_pending_proposal(self, tracker: _TripTracker) -> None:
        if tracker.pending_proposal_id and self.monitor is not None:
            try:
                proposal = self.monitor.store.get_proposal(tracker.pending_proposal_id)
            except Exception:
                return
            if proposal.get("status") != "pending":
                tracker.pending_proposal_id = None

    def _check_delay_proposal(
        self,
        itinerary_id: str,
        day: int,
        minutes_behind: int,
        now: datetime,
        delay_from: datetime,
        tracker: _TripTracker,
    ) -> None:
        if minutes_behind < DELAY_THRESHOLD_MINUTES:
            tracker.late_since = None
            return

        if tracker.late_since is None:
            tracker.late_since = now
            return

        if (now - tracker.late_since).total_seconds() < DELAY_SUSTAINED_SECONDS:
            return

        if (
            tracker.last_proposal_at is not None
            and (now - tracker.last_proposal_at).total_seconds() < DELAY_COOLDOWN_SECONDS
        ):
            return

        proposal_id = self._trigger_delay_check(itinerary_id, day, minutes_behind, now, delay_from)
        tracker.last_proposal_at = now
        if proposal_id:
            tracker.pending_proposal_id = proposal_id

    def _trigger_delay_check(
        self,
        itinerary_id: str,
        day: int,
        minutes_behind: int,
        now: datetime,
        delay_from: datetime,
    ) -> Optional[str]:
        from_time = delay_from.strftime("%H:%M")

        if self.delay_fn is not None:
            res = self._invoke_delay_fn(itinerary_id, day, minutes_behind, from_time, now)
            if isinstance(res, dict):
                return res.get("id")
            return res

        if self.monitor is not None:
            from ..monitor.graph import run_check

            state = run_check(
                self.monitor,
                itinerary_id,
                now,
                delay={"day": day, "minutes": minutes_behind, "from_time": from_time},
                dry_run=False,
            )
            proposal = state.get("proposal")
            return proposal["id"] if proposal else None

        return None

    def _invoke_delay_fn(
        self,
        itinerary_id: str,
        day: int,
        minutes_behind: int,
        from_time: str,
        now: datetime,
    ) -> Any:
        sig = inspect.signature(self.delay_fn)
        params = sig.parameters
        if "now" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
            return self.delay_fn(itinerary_id, day, minutes_behind, from_time, now=now)
        positional = [
            p
            for p in params.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        if len(positional) >= 5 or any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params.values()):
            return self.delay_fn(itinerary_id, day, minutes_behind, from_time, now)
        return self.delay_fn(itinerary_id, day, minutes_behind, from_time)
