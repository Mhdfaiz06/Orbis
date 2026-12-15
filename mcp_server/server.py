"""Orbis MCP server: lets an AI assistant (Claude Desktop, Cursor, ...) plan
and repair trips through the Orbis HTTP API.

Run: python -m mcp_server (stdio)   Env: ORBIS_API_URL
"""
from __future__ import annotations

import os
import re

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

API = os.getenv("ORBIS_API_URL", "http://localhost:8000").rstrip("/")
mcp = MCPServer("orbis")


def _call(method: str, path: str, **kw) -> dict | list:
    try:
        r = httpx.request(method, API + path, timeout=60.0, **kw)
    except httpx.HTTPError as e:
        raise ToolError(
            f"ORBiS API is unreachable at {API}. Please check whether the backend is running."
        ) from e
    if r.status_code >= 300:
        raise ToolError(f"Orbis API {method} {path} -> {r.status_code}: {r.text[:400]}")
    return r.json() if r.content else {}


def _summary(itn: dict) -> dict:
    """Short form for the assistant: days, times and names only, not the map geometry."""
    return {
        "itinerary_id": itn["itinerary_id"],
        "version": itn.get("version"),
        "days": [
            {
                "day": d["day"],
                "date": d["date"],
                "stops": [
                    {
                        "poi_id": v["poi_id"],
                        "name": v["name"],
                        "arrive": v["arrival"],
                        "leave": v["departure"],
                        "outdoor": v.get("outdoor"),
                    }
                    for v in d["visits"]
                ],
            }
            for d in itn["days"]
        ],
    }


@mcp.tool()
def parse_trip_request(text: str) -> dict:
    """Turn a plain-language trip request into trip preferences. Returns the
    preferences, what is still missing and any assumptions."""
    return _call("POST", "/api/nl/parse", json={"text": text})


_REQUIRED_CORE_FIELDS = ("destination", "start_date", "number_of_days", "budget")


def _default_preferences() -> dict:
    return {
        "currency": "INR",
        "daily_start_time": "09:00",
        "daily_end_time": "18:00",
        "travel_mode": "driving",
        "interests": [],
        "preferred_categories": [],
        "must_visit": [],
        "group_size": 2,
        "accessibility_required": False,
        "weather_condition": "clear",
    }


def _sanitize_region(destination: str) -> str:
    primary = destination.split(",", 1)[0].strip().lower()
    region = re.sub(r"[^a-z0-9_]+", "_", primary).strip("_")
    return region or "munnar"


@mcp.tool()
def plan_trip(preferences: dict) -> dict:
    """Plan a trip from preferences. Requires destination, start_date,
    number_of_days, and budget; merges safe defaults for currency,
    daily_start_time, daily_end_time, travel_mode, interests,
    preferred_categories, must_visit, group_size, accessibility_required,
    and weather_condition. Returns a short summary and the itinerary id."""
    if not isinstance(preferences, dict):
        raise ToolError("preferences must be a JSON object.")

    missing = [
        k for k in _REQUIRED_CORE_FIELDS
        if preferences.get(k) is None or (isinstance(preferences.get(k), str) and not preferences[k].strip())
    ]
    if missing:
        raise ToolError(
            f"Missing required trip preferences: {', '.join(missing)}. "
            "Ask the traveller for these details or call parse_trip_request first."
        )

    merged = _default_preferences()
    for key, value in preferences.items():
        if value is not None or key not in merged:
            merged[key] = value

    region = _sanitize_region(str(merged["destination"]))
    out = _call("POST", "/api/plan", json={"preferences": merged, "region": region})
    return _summary(out["itinerary"])


@mcp.tool()
def get_itinerary(itinerary_id: str) -> dict:
    """Current plan for a trip: days, stops and times."""
    return _summary(_call("GET", f"/api/itineraries/{itinerary_id}"))


@mcp.tool()
def list_proposals(itinerary_id: str) -> dict:
    """Pending repair proposals for a trip (rain, closure, delay). Nothing
    changes until one is accepted."""
    proposals = [
        {
            "id": p["id"],
            "source": p["source"],
            "severity": p["severity"],
            "reason": p["reason"],
            "explanation": p["explanation"],
            "base_version": p["base_version"],
        }
        for p in _call("GET", "/api/proposals", params={"itinerary_id": itinerary_id, "status": "pending"})
    ]
    return {"proposals": proposals}


@mcp.tool()
def decide_proposal(proposal_id: str, base_version: int, accept: bool, note: str = "") -> dict:
    """Accept or decline a repair proposal. Only call this after the
    traveller has said yes or no."""
    if accept:
        return _summary(
            _call("POST", f"/api/proposals/{proposal_id}/accept", json={"base_version": base_version})
        )
    return _call("POST", f"/api/proposals/{proposal_id}/decline", json={"note": note})


@mcp.tool()
def report_delay(itinerary_id: str, day: int, minutes: int, from_time: str) -> dict:
    """Tell Orbis the traveller is running late (from_time as HH:MM). Returns
    a proposal to review; nothing is applied."""
    return _call(
        "POST",
        f"/api/itineraries/{itinerary_id}/delay",
        json={"day": day, "minutes": minutes, "from_time": from_time, "commit": False},
    )


@mcp.tool()
def discover_places(
    region: str = "munnar",
    month: int | None = None,
    interests: list[str] | str | None = None,
    itinerary_id: str | None = None,
) -> dict | list:
    """Discover ranked, season-aware place recommendations for a region and month
    through GET /api/discover."""
    params: dict[str, str | int] = {"region": region}
    if month is not None:
        params["month"] = int(month)
    if interests:
        if isinstance(interests, str):
            joined = interests.strip()
        else:
            joined = ",".join(str(item).strip() for item in interests if str(item).strip())
        if joined:
            params["interests"] = joined
    if itinerary_id:
        params["itinerary_id"] = itinerary_id
    return _call("GET", "/api/discover", params=params)


@mcp.tool()
def import_place(google_place_id: str, region: str = "munnar") -> dict:
    """Import a place from Google Places into the local Orbis catalog
    (POST /api/places/import). Ask the user for explicit confirmation before
    calling this tool."""
    return _call(
        "POST",
        "/api/places/import",
        json={"google_place_id": google_place_id, "region": region},
    )