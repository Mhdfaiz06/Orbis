"""The six stages of Low, Tekler and Cheah (2021), run for ONE place at a time. One function per stage, each pure
(network only in stage 1, through injected clients) and unit-tested.

  1 procurement      stage1_procure     our stored record + Google Place Details (+ website/web in phase 4)
  2 standardisation  stage2_standardise one SourceRecord shape (normalisers in normalize.py)
  3 taxonomy         stage3_taxonomy    rules -> strict trigram -> enum-constrained LLM (taxonomy.py)
  4 matching         stage4_match       exact id -> distance + name trigram -> phone/website (Piech et al. 2020)
  5 unification      stage5_unify       field-wise authority ranking, conflicts kept (Low et al. Table 3)
  6 verification     stage6_verify      programmatic checks -> requires_verification + reasons

Missing attributes are marked None and never imputed (Piech's S3 strategy). No training data exists for the Random
Forest matcher in the paper, so matching is rule-based; every decision is logged with its score.
"""

from __future__ import annotations

import logging
import re
from typing import Callable, Optional

from fetch_engine.dedup import similarity

from .models import CONF_LLM, CONF_RULE, CONF_SOURCE, CuratedPlace, SourceRecord, completeness
from .normalize import normalise_phone, normalise_url, url_host
from .sources import GooglePlaces, Wikidata, google_record, haversine_m
from .taxonomy import LLMCall, TaxonomyResult, map_taxonomy

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------- stage 1

def stage1_procure(stored: SourceRecord, google: Optional[GooglePlaces], fetched_at: str,
                   extra: Optional[list[SourceRecord]] = None,
                   wikidata: Optional[Wikidata] = None) -> tuple[list[SourceRecord], list[str]]:
    """Candidate records for one place. Google is asked by place id, else found by name and location (top result
    within 300 m only). A failing source is a note, never a crash: the place still gets the records that worked."""

    records, notes = [stored], []
    if google is not None and stored.name and stored.lat is not None and stored.lon is not None:
        try:
            place_id = stored.google_place_id or google.find_id(stored.name, stored.lat, stored.lon)
            if place_id:
                records.append(google_record(google.details(place_id), fetched_at))
            else:
                notes.append("google: no result within 300 m")
        except Exception as e:  # network, quota, bad payload: logged and reported, the pipeline goes on
            logger.warning("Google Places failed for %r: %s", stored.name, e)
            notes.append(f"google: {type(e).__name__}")
    if wikidata is not None and stored.wikidata_id:
        try:
            rec = wikidata.record(stored.wikidata_id, fetched_at)
            if rec:
                records.append(rec)
        except Exception as e:
            logger.warning("Wikidata failed for %s: %s", stored.wikidata_id, e)
            notes.append(f"wikidata: {type(e).__name__}")
    records += extra or []
    return records, notes


# ---------------------------------------------------------------------------- stage 2

def stage2_standardise(records: list[SourceRecord]) -> list[SourceRecord]:
    """Records are normalised as they are built (normalize.py); here: drop empty strings, re-check phone/URL, and drop
    coordinates that are not numbers (kept as None, not guessed)."""

    for r in records:
        if isinstance(r.name, str):
            r.name = re.sub(r"\s+", " ", r.name).strip() or None
        r.phone = normalise_phone(r.phone) if r.phone else None
        r.website = normalise_url(r.website) if r.website else None
        if not isinstance(r.lat, (int, float)) or not isinstance(r.lon, (int, float)):
            r.lat = r.lon = None
    return records


# ---------------------------------------------------------------------------- stage 3

def stage3_taxonomy(records: list[SourceRecord], llm: Optional[LLMCall] = None,
                    description: Optional[str] = None) -> TaxonomyResult:
    return map_taxonomy(records, llm=llm, description=description)


# ---------------------------------------------------------------------------- stage 4

ACCEPT = 0.75
AMBIGUOUS = 0.5
RADIUS_M = 50.0
LARGE_RADIUS_M = 100.0   # national parks, beaches, waterfalls, hills: the pin can be anywhere on a large area
HARD_CAP_M = 300.0
_LARGE = {"natural_landscape", "wildlife_reserve", "beach_waterfront"}
_GENERIC = {"temple", "beach", "church", "mosque", "falls", "waterfalls", "waterfall", "view", "viewpoint", "point",
            "park", "the", "sree", "sri", "shri", "of", "and", "dam", "lake", "museum"}


def compare_name(name: str) -> str:
    """Lower-case, token-sorted, generic words removed (only for comparing, never for display)."""

    tokens = [t for t in re.findall(r"[a-z0-9]+", name.lower()) if t not in _GENERIC]
    return " ".join(sorted(tokens)) or " ".join(sorted(re.findall(r"[a-z0-9]+", name.lower())))


def match_score(base: SourceRecord, cand: SourceRecord, large: bool = False) -> dict:
    """Score in [0, 1] with the features used; a missing feature is None (-1 in Piech), not imputed."""

    ids = [(a, b) for a, b in ((base.google_place_id, cand.google_place_id), (base.osm_id, cand.osm_id),
                               (base.wikidata_id, cand.wikidata_id)) if a and b]
    if any(a == b for a, b in ids):
        return {"score": 1.0, "by": "id", "distance_m": None, "name_sim": None, "secondary": None}

    radius = LARGE_RADIUS_M if large else RADIUS_M
    dist = (haversine_m(base.lat, base.lon, cand.lat, cand.lon)
            if None not in (base.lat, base.lon, cand.lat, cand.lon) else None)
    name_sim = similarity(compare_name(base.name), compare_name(cand.name)) if base.name and cand.name else None
    secondary = None
    if base.phone and cand.phone:
        secondary = base.phone == cand.phone
    if base.website and cand.website and not secondary:
        secondary = url_host(base.website) == url_host(cand.website)

    if dist is not None and dist > HARD_CAP_M:
        return {"score": 0.0, "by": "too_far", "distance_m": round(dist, 1), "name_sim": name_sim, "secondary": secondary}
    near = None if dist is None else max(0.0, 1.0 - dist / radius) if dist <= radius else 0.0
    parts = [(0.6, name_sim), (0.4, near)]
    have = [(w, v) for w, v in parts if v is not None]
    score = sum(w * v for w, v in have) / sum(w for w, _ in have) if have else 0.0
    by = "rules"
    if secondary:  # same phone or same website host: a match rule of its own (spec 6, stage 4)
        score, by = max(score, ACCEPT), "secondary"
    return {"score": round(score, 3), "by": by, "distance_m": None if dist is None else round(dist, 1),
            "name_sim": None if name_sim is None else round(name_sim, 3), "secondary": secondary}


def stage4_match(base: SourceRecord, candidates: list[SourceRecord], large: bool = False) -> list[dict]:
    """Decide for each candidate: accept (>= 0.75), ambiguous (0.5-0.75, kept but flagged), reject (< 0.5)."""

    out = []
    for cand in candidates:
        s = match_score(base, cand, large=large)
        decision = "accept" if s["score"] >= ACCEPT else "ambiguous" if s["score"] >= AMBIGUOUS else "reject"
        out.append({"source": cand.source, "source_id": cand.source_id, "decision": decision, **s})
        logger.info("match %s %s -> %s %s", base.name, cand.source, decision, s)
    return out


# ---------------------------------------------------------------------------- stage 5

# Authority per field (Low et al. Table 3, adapted): lower index = more authoritative. "google_stale" is Google data
# past its freshness TTL (spec 11): it still counts, below OpenStreetMap and Wikidata, and is marked "may be out of date".
AUTHORITY = {
    "opening_hours": ("google", "website", "web", "osm", "wikidata", "google_stale"),
    "phone": ("google", "website", "web", "osm", "wikidata", "google_stale"),
    "status": ("google", "website", "osm", "wikidata", "google_stale"),
    "website": ("google", "wikidata", "osm", "google_stale"),
    "entry_fee": ("website", "web", "wikidata"),          # Google has no fee
    "booking": ("website", "web", "wikidata"),
    "name": ("google", "osm", "wikidata", "google_stale"),
    "address": ("google", "website", "osm", "wikidata", "google_stale"),
    "rating": ("google", "google_stale"), "rating_count": ("google", "google_stale"),
    "price_level": ("google", "google_stale"), "maps_url": ("google", "google_stale"),
}
# Location: our point (data file, built from OSM) first; Google's only when we have none (spec 11: never overwritten
# silently; more than LOCATION_MISMATCH_M away is flagged for review).
LOCATION_SOURCES = ("osm", "wikidata", "google", "google_stale")
LOCATION_MISMATCH_M = 150.0


def _rank(field: str, source: str) -> int:
    order = AUTHORITY.get(field, ())
    return order.index(source) if source in order else len(order) + 1


def _open_days(hours: Optional[dict]) -> Optional[set[str]]:
    return None if not hours else {p["day"] for p in hours.get("periods", [])}


def stage5_unify(poi_id: str, base: SourceRecord, records: list[SourceRecord], tax: TaxonomyResult) -> CuratedPlace:
    """One CuratedPlace from the accepted records. Field by field the highest-authority non-empty value wins (longest
    string among equals); conflicts are listed with both values. A material conflict (open on a day one source says
    is closed) needs review; a different phone format does not."""

    place = CuratedPlace(id=poi_id, name=None, lat=None, lon=None)
    for field in AUTHORITY:
        have = [(r, getattr(r, field)) for r in records if getattr(r, field) not in (None, "", [], {})]
        if not have:
            continue
        have.sort(key=lambda x: (_rank(field, x[0].source), -len(str(x[1]))))
        best_rec, best = have[0]
        place.set(field, best, best_rec.source, best_rec.fetched_at, CONF_SOURCE)
        for rec, value in have[1:]:
            if value != best and field in ("name", "phone", "website", "opening_hours", "status", "entry_fee"):
                place.conflicts.append({"field": field, "chosen": best, "chosen_source": best_rec.source,
                                        "other": value, "other_source": rec.source})
                if field == "opening_hours" and _open_days(value) != _open_days(best):
                    place.flag("hours_conflict")
                if field == "status":
                    place.flag("status_conflict")

    names = {r.name for r in records if r.name}
    place.names_alt = sorted(n for n in names if n != place.name)

    # location: the most authoritative source with coordinates (ours first); Google far from it is flagged, not used
    located = [r for r in records if r.lat is not None and r.lon is not None]
    if located:
        best = min(located, key=lambda r: _rank_loc(r.source))
        place.lat, place.lon = round(best.lat, 6), round(best.lon, 6)
        place.provenance["location"] = {"source": best.source, "fetched_at": best.fetched_at, "confidence": CONF_SOURCE}
        for r in located:
            if r.source in ("google", "google_stale") and r is not best and                     haversine_m(best.lat, best.lon, r.lat, r.lon) > LOCATION_MISMATCH_M:
                place.flag("location_mismatch")

    # categories, tags, ids: union
    if tax.category:
        conf = CONF_LLM if tax.confidence == CONF_LLM else CONF_RULE
        place.set("category", tax.category, tax.source or "rules", base.fetched_at, conf)
        place.set("subcategory", tax.subcategory, tax.source or "rules", base.fetched_at, conf)
    for name in ("safety", "accessibility", "monsoon_risk"):
        place.set(name, getattr(tax, name), "llm", base.fetched_at, CONF_LLM)
    place.tags = sorted({t for r in records for t in r.types})
    for r in records:
        for key, value in (("google", r.google_place_id), ("osm", r.osm_id), ("wikidata", r.wikidata_id)):
            if value:
                place.source_ids[key] = value
    if tax.reason:
        place.flag(tax.reason)
    place.fetched_at = max(r.fetched_at for r in records)
    return place


def _rank_loc(source: str) -> int:
    return LOCATION_SOURCES.index(source) if source in LOCATION_SOURCES else len(LOCATION_SOURCES)


# ---------------------------------------------------------------------------- stage 6

KERALA_BBOX = (8.17, 74.85, 12.80, 77.42)  # south, west, north, east
UrlCheck = Callable[[str], bool]  # optional HEAD check (2 s); None = not checked


def stage6_verify(place: CuratedPlace, records: list[SourceRecord], url_check: Optional[UrlCheck] = None) -> CuratedPlace:
    """Programmatic checks. Each failure adds a reason and sets requires_verification."""

    s, w, n, e = KERALA_BBOX
    if place.lat is None or place.lon is None:
        place.flag("no_location")
    else:
        if not (s <= place.lat <= n and w <= place.lon <= e):
            place.flag("outside_kerala")
        for r in records:
            if r.lat is not None and haversine_m(place.lat, place.lon, r.lat, r.lon) > HARD_CAP_M:
                place.flag(f"source_far:{r.source}")
    for r in records:
        raw_phone = (r.raw or {}).get("internationalPhoneNumber") or (r.raw or {}).get("nationalPhoneNumber") \
            if isinstance(r.raw, dict) else None
        if raw_phone and normalise_phone(raw_phone) is None:
            place.flag("phone_unparseable")
    if place.website and url_check is not None:
        try:
            if not url_check(place.website):
                place.flag("website_unreachable")
        except Exception as ex:
            logger.warning("website check failed for %s: %s", place.website, ex)
    if place.opening_hours:
        periods = place.opening_hours.get("periods", [])
        for p in periods:
            if not (p["open"] < p["close"] or p["close"] == "24:00" or p["close"] < p["open"]):
                place.flag("hours_suspect")  # open == close
        all_day = periods and all(p["open"] == "00:00" and p["close"] == "24:00" for p in periods)
        if all_day and place.category == "worship_site":
            place.flag("hours_24h_worship")
    if place.status == "CLOSED_PERMANENTLY":
        place.flag("closed_permanently")
    elif place.status == "CLOSED_TEMPORARILY":
        place.flag("closed_temporarily")
    fee = place.entry_fee or {}
    if isinstance(fee.get("amount"), (int, float)) and fee["amount"] < 0:
        place.flag("fee_negative")
    place.completeness = completeness(place)
    return place


# ---------------------------------------------------------------------------- all six

def large_venue(stored: SourceRecord, tax: TaxonomyResult) -> bool:
    return tax.category in _LARGE


def run_pipeline(poi_id: str, stored: SourceRecord, google: Optional[GooglePlaces], fetched_at: str,
                 llm: Optional[LLMCall] = None, description: Optional[str] = None,
                 extra: Optional[list[SourceRecord]] = None, url_check: Optional[UrlCheck] = None,
                 wikidata: Optional[Wikidata] = None) -> tuple[CuratedPlace, list[SourceRecord], list[str]]:
    records, notes = stage1_procure(stored, google, fetched_at, extra, wikidata)
    records = stage2_standardise(records)
    tax = stage3_taxonomy(records, llm=llm, description=description)
    decisions = stage4_match(records[0], records[1:], large=large_venue(records[0], tax))
    kept = [records[0]]
    for rec, d in zip(records[1:], decisions):
        if d["decision"] in ("accept", "ambiguous"):
            kept.append(rec)
    place = stage5_unify(poi_id, records[0], kept, tax)
    place.match_log = decisions + [{"note": n} for n in notes]
    if any(d["decision"] == "ambiguous" for d in decisions):
        place.flag("ambiguous_match")
    return stage6_verify(place, kept, url_check), records, notes
