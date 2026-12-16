"""Safe Google Place ID matching helpers for ORBiS POIs (M1-A).

Matches existing local POIs against Google Places Text Search candidates using
``fetch_engine.dedup`` distance and trigram similarity rules. Never invents or
guesses IDs, skips generic names, flags local/candidate ambiguities, and
rejects duplicate Google Place ID claims.
"""

from __future__ import annotations

import logging
import time
from copy import deepcopy
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

import httpx

from .. import config
from ..dedup import haversine_m, normalise_name, similarity
from backend.app.places.fields import search_tier_of

from .places_cap import make_places_daily_cap

logger = logging.getLogger(__name__)

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
SEARCH_FIELD_MASK = "places.id,places.displayName,places.location"
DEFAULT_MATCH_RADIUS_M = 300.0
DEFAULT_MIN_SIMILARITY = 0.45
DEFAULT_AMBIGUITY_MARGIN = 0.08
DEFAULT_LOCAL_CLOSE_RADIUS_M = 150.0
DEFAULT_LOCAL_CLOSE_SIMILARITY = 0.35

GENERIC_EXACT_NAMES = frozenset({
    "temple",
    "mosque",
    "church",
    "masjid",
    "kappela",
    "chapel",
    "viewpoint",
    "view point",
    "waterfall",
    "waterfalls",
    "park",
    "park area",
    "parish hall",
    "auditorium",
    "audiotrium",
    "hall",
    "market",
    "museum",
    "lake",
    "dam",
    "garden",
    "gardens",
    "siva temple",
    "shiva temple",
    "sndp temple",
    "jeep safari",
    "photo point",
    "csi church",
    "tea paddies",
    "tea plantation",
    "fish spa",
})

_GENERIC_TOKENS = frozenset({
    "temple",
    "mosque",
    "church",
    "masjid",
    "kappela",
    "chapel",
    "viewpoint",
    "view",
    "point",
    "waterfall",
    "waterfalls",
    "park",
    "area",
    "parish",
    "hall",
    "market",
    "museum",
    "lake",
    "dam",
    "garden",
    "gardens",
})


def _poi_ref(poi: Mapping[str, Any], idx: int) -> str:
    for field in ("poi_key", "poi_id", "key"):
        val = poi.get(field)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return f"index:{idx}"


def is_generic_name(name: Any) -> bool:
    """Return True when a POI name is blank, too generic, or lacks landmark identity."""

    norm = normalise_name(str(name or ""))
    if not norm or len(norm) < 4:
        return True
    if norm in GENERIC_EXACT_NAMES:
        return True
    tokens = norm.split()
    return all(tok in _GENERIC_TOKENS for tok in tokens)


def find_local_ambiguities(
    pois: Sequence[Mapping[str, Any]],
    *,
    close_radius_m: float = DEFAULT_LOCAL_CLOSE_RADIUS_M,
    close_min_similarity: float = DEFAULT_LOCAL_CLOSE_SIMILARITY,
) -> dict[str, list[str]]:
    """Detect duplicate names and close-proximity near-duplicates inside a local POI list."""

    reasons_by_ref: dict[str, list[str]] = {}
    by_norm: dict[str, list[tuple[str, Mapping[str, Any]]]] = {}
    indexed: list[tuple[str, Mapping[str, Any]]] = []

    for idx, poi in enumerate(pois):
        ref = _poi_ref(poi, idx)
        indexed.append((ref, poi))
        norm = normalise_name(str(poi.get("name") or ""))
        if norm:
            by_norm.setdefault(norm, []).append((ref, poi))

    for norm, group in by_norm.items():
        if len(group) > 1:
            peers = ", ".join(r for r, _ in group)
            for ref, _ in group:
                reasons_by_ref.setdefault(ref, []).append(
                    f"duplicate_catalog_name ({norm!r}: {peers})"
                )

    for i, (ref_a, a) in enumerate(indexed):
        lat_a, lon_a = a.get("latitude"), a.get("longitude")
        if not isinstance(lat_a, (int, float)) or not isinstance(lon_a, (int, float)):
            continue
        for ref_b, b in indexed[i + 1 :]:
            lat_b, lon_b = b.get("latitude"), b.get("longitude")
            if not isinstance(lat_b, (int, float)) or not isinstance(lon_b, (int, float)):
                continue
            dist = haversine_m(float(lat_a), float(lon_a), float(lat_b), float(lon_b))
            if dist <= close_radius_m:
                sim = similarity(str(a.get("name") or ""), str(b.get("name") or ""))
                if sim >= close_min_similarity:
                    reasons_by_ref.setdefault(ref_a, []).append(
                        f"near_duplicate_neighbor ({ref_b} '{b.get('name')}', {dist:.1f}m, sim={sim:.2f})"
                    )
                    reasons_by_ref.setdefault(ref_b, []).append(
                        f"near_duplicate_neighbor ({ref_a} '{a.get('name')}', {dist:.1f}m, sim={sim:.2f})"
                    )

    return reasons_by_ref


def _default_search_post(url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
    resp = httpx.post(url, headers=headers, json=body, timeout=config.HTTP_CONNECT_TIMEOUT_S)
    resp.raise_for_status()
    return resp.json()


def _normalize_candidate(raw: Mapping[str, Any]) -> Optional[dict[str, Any]]:
    gp_id = raw.get("id") or raw.get("google_place_id")
    if not isinstance(gp_id, str) or not gp_id.strip():
        return None
    display = raw.get("displayName")
    cand_name = display.get("text") if isinstance(display, dict) else raw.get("name")
    if not isinstance(cand_name, str) or not cand_name.strip():
        return None
    loc = raw.get("location") if isinstance(raw.get("location"), Mapping) else {}
    lat = loc.get("latitude") if "latitude" in loc else raw.get("latitude", raw.get("lat"))
    lon = loc.get("longitude") if "longitude" in loc else raw.get("longitude", raw.get("lon"))
    if isinstance(lat, bool) or isinstance(lon, bool) or not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return None
    return {
        "google_place_id": gp_id.strip(),
        "name": cand_name.strip(),
        "latitude": float(lat),
        "longitude": float(lon),
    }


def search_google_candidates(
    name: str,
    latitude: float,
    longitude: float,
    *,
    api_key: Optional[str] = None,
    radius_m: float = DEFAULT_MATCH_RADIUS_M,
    max_results: int = 5,
    http_post: Optional[Callable[[str, dict[str, str], dict[str, Any]], dict[str, Any]]] = None,
) -> list[dict[str, Any]]:
    """Query Google Places Text Search (New) with a minimal location-biased field mask."""

    resolved_key = (api_key or "").strip()
    if not resolved_key and http_post is None:
        resolved_key = config.require_env("GOOGLE_PLACES_API_KEY")

    headers = {
        "X-Goog-Api-Key": resolved_key,
        "X-Goog-FieldMask": SEARCH_FIELD_MASK,
        "Content-Type": "application/json",
    }
    body = {
        "textQuery": name,
        "maxResultCount": max(1, min(int(max_results), 10)),
        "locationBias": {
            "circle": {
                "center": {"latitude": float(latitude), "longitude": float(longitude)},
                "radius": float(radius_m),
            }
        },
    }
    poster = http_post or _default_search_post
    payload = poster(SEARCH_URL, headers, body)
    return list((payload or {}).get("places") or [])


def evaluate_candidate_matches(
    poi: Mapping[str, Any],
    candidates: Sequence[Mapping[str, Any]],
    *,
    max_distance_m: float = DEFAULT_MATCH_RADIUS_M,
    min_similarity: float = DEFAULT_MIN_SIMILARITY,
    ambiguity_margin: float = DEFAULT_AMBIGUITY_MARGIN,
) -> dict[str, Any]:
    """Evaluate Google Text Search candidates for one POI using distance and trigram checks."""

    poi_name = str(poi.get("name") or "").strip()
    lat = poi.get("latitude")
    lon = poi.get("longitude")
    if not poi_name or not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return {"status": "rejected", "reason": "invalid_local_poi"}

    passed: list[dict[str, Any]] = []
    rejected_notes: list[dict[str, Any]] = []

    for raw in candidates:
        cand = _normalize_candidate(raw)
        if cand is None:
            continue
        dist_m = round(haversine_m(float(lat), float(lon), cand["latitude"], cand["longitude"]), 2)
        sim = round(similarity(poi_name, cand["name"]), 4)
        evaluated = {
            "google_place_id": cand["google_place_id"],
            "matched_name": cand["name"],
            "distance_m": dist_m,
            "similarity": sim,
        }
        if dist_m > max_distance_m:
            evaluated["reason"] = f"distance_exceeded ({dist_m}m > {max_distance_m:g}m)"
            rejected_notes.append(evaluated)
            continue
        if sim < min_similarity:
            evaluated["reason"] = f"low_name_similarity ({sim:.2f} < {min_similarity:.2f})"
            rejected_notes.append(evaluated)
            continue
        passed.append(evaluated)

    if not passed:
        if not rejected_notes:
            return {"status": "rejected", "reason": "no_google_results"}
        best_rej = min(rejected_notes, key=lambda r: (r["distance_m"], -r["similarity"]))
        return {
            "status": "rejected",
            "reason": best_rej["reason"],
            "best_candidate": best_rej,
        }

    # Deduplicate same google_place_id if returned twice, then rank by similarity desc, distance asc.
    by_id: dict[str, dict[str, Any]] = {}
    for cand in passed:
        gid = cand["google_place_id"]
        prev = by_id.get(gid)
        if prev is None or (-cand["similarity"], cand["distance_m"]) < (-prev["similarity"], prev["distance_m"]):
            by_id[gid] = cand

    ranked = sorted(
        by_id.values(),
        key=lambda c: (-c["similarity"], c["distance_m"], c["google_place_id"]),
    )
    if len(ranked) >= 2 and abs(ranked[0]["similarity"] - ranked[1]["similarity"]) < ambiguity_margin:
        return {
            "status": "ambiguous",
            "reason": "multiple_google_candidates_close_score",
            "candidates": ranked[:2],
        }

    winner = ranked[0]
    return {
        "status": "proposed",
        **winner,
    }


def _extract_candidates(
    search_fn: Any,
    poi: Mapping[str, Any],
) -> Sequence[Mapping[str, Any]]:
    if hasattr(search_fn, "search_candidates"):
        return list(search_fn.search_candidates(poi))
    if hasattr(search_fn, "search_text"):
        return list(
            search_fn.search_text(
                str(poi["name"]),
                lat=float(poi["latitude"]),
                lon=float(poi["longitude"]),
            )
        )
    if callable(search_fn):
        return list(search_fn(poi))
    raise TypeError("search_fn must be callable or implement .search_candidates/.search_text.")


def match_pois_to_google(
    pois: Sequence[Mapping[str, Any]],
    *,
    search_fn: Any = None,
    max_distance_m: float = DEFAULT_MATCH_RADIUS_M,
    min_similarity: float = DEFAULT_MIN_SIMILARITY,
    ambiguity_margin: float = DEFAULT_AMBIGUITY_MARGIN,
    max_queries: Optional[int] = None,
    sleep_s: float = 0.0,
    dry_run: bool = True,
    include_local_ambiguities: bool = True,
    sleeper: Callable[[float], None] = time.sleep,
    daily_cap: Any = None,
    usage_path: Optional[Path] = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Match POIs to Google Place IDs safely, with duplicate-claim and dry-run protection."""

    working = [deepcopy(dict(poi)) for poi in pois]
    local_ambiguities = find_local_ambiguities(working) if include_local_ambiguities else {}
    # Text Search with id, display name and location bills at Pro; counted in the shared Places ledger
    cap = daily_cap if daily_cap is not None else make_places_daily_cap(
        usage_path=usage_path, tier=search_tier_of(SEARCH_FIELD_MASK.split(",")))

    existing_ids: dict[str, str] = {}
    for idx, poi in enumerate(working):
        gp = poi.get("google_place_id")
        if isinstance(gp, str) and gp.strip():
            existing_ids[gp.strip()] = _poi_ref(poi, idx)

    proposed: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    skipped_generic: list[dict[str, Any]] = []
    ambiguous: list[dict[str, Any]] = []
    already_matched: list[dict[str, Any]] = []
    pending_queries: list[dict[str, Any]] = []

    queried = 0
    daily_cap_reached = False
    for idx, poi in enumerate(working):
        ref = _poi_ref(poi, idx)
        name = str(poi.get("name") or "")

        existing_gp = poi.get("google_place_id")
        if isinstance(existing_gp, str) and existing_gp.strip():
            already_matched.append({"ref": ref, "name": name, "google_place_id": existing_gp.strip()})
            continue

        if is_generic_name(name):
            skipped_generic.append({"ref": ref, "name": name, "reason": "generic_name"})
            continue

        if ref in local_ambiguities:
            ambiguous.append({
                "ref": ref,
                "name": name,
                "reason": "local_catalog_ambiguity",
                "details": local_ambiguities[ref],
            })
            continue

        if search_fn is None:
            pending_queries.append({"ref": ref, "name": name, "latitude": poi.get("latitude"), "longitude": poi.get("longitude")})
            continue

        if max_queries is not None and queried >= max_queries:
            pending_queries.append({"ref": ref, "name": name, "reason": "max_queries_limit"})
            continue

        if not dry_run and not cap.take():
            if not daily_cap_reached:
                logger.warning("PLACES_DAILY_CAP (%d) reached; stopping Google matching.", cap.limit)
            daily_cap_reached = True
            pending_queries.append({"ref": ref, "name": name, "reason": "daily_cap_reached"})
            continue

        if queried > 0 and sleep_s > 0:
            sleeper(sleep_s)
        queried += 1

        try:
            candidates = _extract_candidates(search_fn, poi)
        except Exception as exc:
            rejected.append({"ref": ref, "name": name, "reason": f"search_error: {exc}"})
            continue

        verdict = evaluate_candidate_matches(
            poi,
            candidates,
            max_distance_m=max_distance_m,
            min_similarity=min_similarity,
            ambiguity_margin=ambiguity_margin,
        )
        verdict_item = {"idx": idx, "ref": ref, "name": name, **verdict}
        if verdict["status"] == "proposed":
            proposed.append(verdict_item)
        elif verdict["status"] == "ambiguous":
            verdict_item.pop("idx", None)
            ambiguous.append(verdict_item)
        else:
            verdict_item.pop("idx", None)
            rejected.append(verdict_item)

    # Reject any Google Place ID claimed by multiple POIs or colliding with an existing ID.
    claimants: dict[str, list[dict[str, Any]]] = {}
    for item in proposed:
        claimants.setdefault(item["google_place_id"], []).append(item)

    duplicate_claims: dict[str, list[str]] = {}
    accepted_proposed: list[dict[str, Any]] = []
    for item in proposed:
        gid = item["google_place_id"]
        same_id_items = claimants[gid]
        if len(same_id_items) > 1 or gid in existing_ids:
            refs = [x["ref"] for x in same_id_items]
            if gid in existing_ids:
                refs = [existing_ids[gid], *refs]
            duplicate_claims[gid] = refs
            ambiguous.append({
                "ref": item["ref"],
                "name": item["name"],
                "reason": "duplicate_google_place_id_claim",
                "google_place_id": gid,
                "claiming_refs": refs,
            })
            continue
        accepted_proposed.append(item)

    if not dry_run:
        for item in accepted_proposed:
            working[item["idx"]]["google_place_id"] = item["google_place_id"]

    clean_proposed = [{k: v for k, v in item.items() if k != "idx"} for item in accepted_proposed]
    unresolved_count = len(
        [
            poi
            for poi in working
            if not (isinstance(poi.get("google_place_id"), str) and poi["google_place_id"].strip())
        ]
    )
    report: dict[str, Any] = {
        "dry_run": dry_run,
        "total_pois": len(working),
        "queries_run": queried,
        "already_matched": already_matched,
        "proposed": clean_proposed,
        "rejected": rejected,
        "skipped_generic": skipped_generic,
        "ambiguous": ambiguous,
        "duplicate_claims": duplicate_claims,
        "pending_queries": pending_queries,
        "unresolved_count": unresolved_count,
        "daily_cap_reached": daily_cap_reached,
        "daily_cap": cap.status(),
    }
    return working, report
