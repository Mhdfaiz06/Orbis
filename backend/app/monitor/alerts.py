"""Alerts (spec 9): information about conditions that touch a trip, separate from proposals (changes needing consent).

An alert is computed from the world, not only from planned-time forecasts: the located events (Simulation: the
simulator's rain, closures, jams in a circle), the traveller's position and remaining route, and the remaining stops
with their expected times. Look-ahead: max(45 simulated minutes, 15 km of remaining route). Each alert says what it
affects (the vehicle, the route ahead, a stop) and offers honest actions; when the monitor has a pending proposal for
the same trip it is linked, so the app can show the reroute card.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Optional

LOOKAHEAD_MIN = 45
LOOKAHEAD_KM = 15.0

KIND_OF = {
    "rain": "weather", "heavy_rain": "weather", "thunderstorm": "weather", "fog": "weather",
    "flood": "closure", "landslide": "closure", "road_closed": "closure",
    "traffic_jam": "traffic", "accident": "traffic", "crowd": "crowd",
}
ACTIONS = {
    "weather": ["continue", "replan"],
    "closure": ["reroute", "wait", "replan"],
    "traffic": ["reroute", "continue"],
    "crowd": ["continue", "replan"],
}


def metres(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    lat = math.radians((lat1 + lat2) / 2)
    return math.hypot((lon2 - lon1) * 111320.0 * math.cos(lat), (lat2 - lat1) * 110540.0)


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(str(value)).replace(tzinfo=None)


def _inside(e: dict, lat: float, lon: float) -> bool:
    return metres(e["lat"], e["lon"], lat, lon) <= e["radius_m"]


def remaining_stops(itinerary, day: int, done: set[str], now: datetime, vehicle: Optional[dict]) -> list[dict]:
    """Planned stops still ahead today with an expected arrival: from the vehicle's ETA to the next stop when known,
    then the plan's visit and travel times; else the planned times (never before now)."""
    route = itinerary.daily_routes.get(day)
    if route is None:
        return []
    out = []
    eta: Optional[datetime] = None
    if vehicle and vehicle.get("eta_next"):
        eta = _ts(vehicle["eta_next"])
    for v in route.visits:
        if v.poi.id in done or str(getattr(v.status, "value", v.status)) != "planned":
            continue
        if eta is None:
            arrive = max(v.arrival_time, now)
        else:
            arrive = eta if not out else out[-1]["leave"] + timedelta(minutes=v.travel_time_from_previous or 0)
        stay = (v.departure_time - v.arrival_time)
        out.append({"poi_id": v.poi.id, "name": v.poi.name, "lat": v.poi.location.latitude,
                    "lon": v.poi.location.longitude, "arrive": arrive, "leave": arrive + stay})
        eta = eta or arrive
    return out


def route_ahead(legs: list[dict], stops: list[dict], vehicle: Optional[dict], km: float) -> list[tuple[float, float]]:
    """Points of the remaining road up to `km` ahead: the legs to the remaining stops (road geometry when the plan
    has it, else straight), starting from the vehicle."""
    pts: list[tuple[float, float]] = []
    if vehicle:
        pts.append((vehicle["lat"], vehicle["lon"]))
    ids = [s["poi_id"] for s in stops]
    for leg in legs:
        if leg.get("to_poi_id") not in ids:
            continue
        coords = (leg.get("geometry") or {}).get("coordinates") or []
        stop = next(s for s in stops if s["poi_id"] == leg["to_poi_id"])
        line = [(c[1], c[0]) for c in coords] or [(stop["lat"], stop["lon"])]
        if vehicle and leg["to_poi_id"] == ids[0] and len(line) > 1:
            # from the nearest point of the first leg to the vehicle on
            near = min(range(len(line)), key=lambda i: metres(line[i][0], line[i][1], vehicle["lat"], vehicle["lon"]))
            line = line[near:]
        pts.extend(line)
    out, walked = [], 0.0
    for i, p in enumerate(pts):
        if i:
            walked += metres(pts[i - 1][0], pts[i - 1][1], p[0], p[1])
        out.append(p)
        if walked > km * 1000:
            break
    return out


def compute_alerts(events: list[dict], stops: list[dict], ahead: list[tuple[float, float]], vehicle: Optional[dict],
                   now: datetime, pending: list[dict]) -> list[dict]:
    horizon = now + timedelta(minutes=LOOKAHEAD_MIN)
    alerts = []
    for e in events:
        start, end = _ts(e["start"]), _ts(e["end"])
        if end <= now:
            continue
        group = KIND_OF.get(e["kind"], "hazard")
        affects, stop_ids, where_name = None, [], None
        if vehicle and _inside(e, vehicle["lat"], vehicle["lon"]) and start <= now:
            affects = "vehicle"
        hit = [s for s in stops if _inside(e, s["lat"], s["lon"]) and s["arrive"] < end and start < s["leave"]
               and s["arrive"] <= horizon + timedelta(hours=3)]
        if hit:
            stop_ids = [s["poi_id"] for s in hit]
            where_name = hit[0]["name"]
            affects = affects or "stop"
        if affects is None and start <= horizon and any(_inside(e, lat, lon) for lat, lon in ahead):
            affects = "route"
        if affects is None:
            continue
        if group == "weather" and affects == "route" and not hit:
            pass  # rain on the road ahead: worth knowing (it slows the drive)
        starts_in = max(0, round((start - now).total_seconds() / 60))
        near = where_name or e.get("label") or e["kind"]
        when = "now" if starts_in == 0 else f"in {starts_in} min"
        title = {"vehicle": f"{e['label']} here", "route": f"{e['label']} on the road ahead",
                 "stop": f"{e['label']} at {where_name}"}[affects]
        proposal = next((p for p in pending if set(stop_ids) & {c.get("poi_id") for c in p.get("changes", [])}), None)
        if proposal is None and group in ("closure", "traffic"):
            proposal = next((p for p in pending), None) if affects in ("route", "vehicle") else None
        alerts.append({
            "id": f"{e['id']}:{affects}",
            "event_id": e["id"],
            "kind": group,
            "event_kind": e["kind"],
            "severity": int(e.get("severity") or 2),
            "title": title,
            "detail": f"{e['label']} from {start:%H:%M} to {end:%H:%M} near {near} ({when}).",
            "where": {"lat": e["lat"], "lon": e["lon"], "name": near, "radius_m": e["radius_m"]},
            "starts_in_min": starts_in,
            "ends_at": end.isoformat(timespec="minutes"),
            "affects": affects,
            "stop_ids": stop_ids,
            "actions": list(ACTIONS.get(group, ["continue"])),
            "proposal_id": proposal["id"] if proposal else None,
        })
    order = {"vehicle": 0, "route": 1, "stop": 2}
    alerts.sort(key=lambda a: (-a["severity"], order[a["affects"]], a["starts_in_min"]))
    return alerts
