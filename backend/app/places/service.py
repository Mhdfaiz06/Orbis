"""PlaceDetailsService.get(poi_id): the curated record for one place, from the cache when fresh, else from the six
stages. Never blocks planning: a 3 s budget; past it the cached (or base) record is returned with
enrichment="pending" and the run finishes in the background and is stored.

Freshness (settings): opening hours and status 7 days, contact/fee/booking 30 days, Google content at most 30 days
(PLACES_GOOGLE_TTL_DAYS, capped at 30 to respect Google's caching terms; the google_place_id itself is kept).
"""

from __future__ import annotations

import logging
import os
import threading
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime, timedelta
from typing import Callable, Optional

from .caps import DailyCap
from .models import CONF_VERIFIED, CuratedPlace
from .pipeline import run_pipeline, stage2_standardise, stage3_taxonomy, stage5_unify, stage6_verify
from .sources import GooglePlaces, Wikidata, stored_record
from .taxonomy import LLMCall

logger = logging.getLogger(__name__)

HOURS_FIELDS = ("opening_hours", "status")
CONTACT_FIELDS = ("phone", "website", "entry_fee", "booking")


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


class PlaceDetailsService:
    def __init__(self, base_lookup: Callable[[str], dict], store, google: Optional[GooglePlaces] = None,
                 llm: Optional[LLMCall] = None, cap: Optional[DailyCap] = None,
                 clock: Callable[[], datetime] = datetime.now, budget_s: Optional[float] = None,
                 ttl_hours_days: Optional[int] = None, ttl_contact_days: Optional[int] = None,
                 google_ttl_days: Optional[int] = None, wikidata: Optional[Wikidata] = None) -> None:
        self.base_lookup = base_lookup
        self.store = store
        self.google = google
        self.llm = llm
        self.wikidata = wikidata
        self.cap = cap or DailyCap(store, "google_places", _env_int("PLACES_DAILY_CAP", 200))
        self.clock = clock
        self.budget_s = budget_s if budget_s is not None else _env_float("PLACES_BUDGET_S", 3.0)
        self.ttl_hours = timedelta(days=ttl_hours_days or _env_int("PLACES_TTL_HOURS_DAYS", 7))
        self.ttl_contact = timedelta(days=ttl_contact_days or _env_int("PLACES_TTL_CONTACT_DAYS", 30))
        self.ttl_google = timedelta(days=min(30, google_ttl_days or _env_int("PLACES_GOOGLE_TTL_DAYS", 30)))
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="places")
        self._inflight: dict[str, Future] = {}
        self._lock = threading.Lock()

    # -- public -----------------------------------------------------------------------------------------------------
    def get(self, poi_id: str, max_age: Optional[timedelta] = None) -> dict:
        """{"place", "stale", "enrichment", "cache", "fetched_at", "expires_at"}. KeyError for an unknown poi_id."""

        now = self._now()
        row = self.store.get(poi_id)
        if row and self._fresh(row, now, max_age):
            return self._answer(row, now, cache="hit", enrichment="done")

        base = self.base_lookup(poi_id)  # KeyError when the place does not exist
        future = self._start(poi_id, base)
        try:
            row = future.result(timeout=self.budget_s)
            return self._answer(row, self._now(), cache="miss", enrichment=row["payload"].get("_enrichment", "done"))
        except FutureTimeout:
            logger.info("place %s: enrichment still running after %.1f s; answering from cache/base", poi_id, self.budget_s)
            if row:
                return self._answer(row, now, cache="stale", enrichment="pending")
            quick = self._base_only(poi_id, base)
            return {"place": quick.to_dict(), "stale": True, "enrichment": "pending", "cache": "none",
                    "fetched_at": quick.fetched_at, "expires_at": None}

    def refresh(self, poi_id: str) -> dict:
        base = self.base_lookup(poi_id)
        row = self._start(poi_id, base, force=True).result(timeout=max(30.0, self.budget_s))
        return self._answer(row, self._now(), cache="miss", enrichment=row["payload"].get("_enrichment", "done"))

    def wait_idle(self, timeout: float = 10.0) -> None:
        """Tests: wait for background runs to finish."""
        with self._lock:
            futures = list(self._inflight.values())
        for f in futures:
            f.result(timeout=timeout)

    def review_queue(self, limit: int = 100) -> list[dict]:
        rows = self.store.review_list(limit)
        return [{"poi_id": r["poi_id"], **self._answer(r, self._now(), cache="hit", enrichment="done"),
                 "raw": self.store.raw(r["poi_id"]),
                 "reviews": self.store.reviews(r["poi_id"])} for r in rows]

    def review(self, poi_id: str, action: str, fields: Optional[dict] = None, note: str = "") -> dict:
        """approve: clears requires_verification, marks flagged fields verified; edit: sets the given fields with
        confidence "verified" (source "review"). Both write an audit row."""

        row = self.store.get(poi_id)
        if row is None:
            raise KeyError(poi_id)
        payload = row["payload"]
        at = self._now().isoformat(timespec="seconds")
        fields = fields or {}
        if action == "edit":
            allowed = set(CuratedPlace.__dataclass_fields__) - {"id", "provenance", "conflicts", "match_log"}
            for k, v in fields.items():
                if k not in allowed:
                    raise ValueError(f"Field {k} cannot be edited.")
                payload[k] = v
                payload["provenance"][k] = {"source": "review", "fetched_at": at, "confidence": CONF_VERIFIED}
        elif action != "approve":
            raise ValueError("action must be approve or edit")
        for k, prov in payload.get("provenance", {}).items():
            if action == "approve":
                prov["confidence"] = CONF_VERIFIED
        payload["requires_verification"] = False
        payload["verification_reasons"] = []
        self.store.put(poi_id, payload, False, row["completeness"], row["fetched_at"], row["expires_at"])
        self.store.add_review({"poi_id": poi_id, "action": action, "fields": fields, "note": note, "at": at})
        return self._answer(self.store.get(poi_id), self._now(), cache="hit", enrichment="done")

    def usage(self) -> dict:
        return {"google_places": self.cap.status(), "google_configured": self.google is not None,
                "llm_configured": self.llm is not None}

    # -- internals ----------------------------------------------------------------------------------------------------
    def _now(self) -> datetime:
        return self.clock().replace(microsecond=0)

    def _fresh(self, row: dict, now: datetime, max_age: Optional[timedelta]) -> bool:
        if now >= datetime.fromisoformat(row["expires_at"]):
            return False
        return max_age is None or now - datetime.fromisoformat(row["fetched_at"]) <= max_age

    def _answer(self, row: dict, now: datetime, cache: str, enrichment: str) -> dict:
        place = {k: v for k, v in row["payload"].items() if not k.startswith("_")}
        return {"place": place, "stale": now >= datetime.fromisoformat(row["expires_at"]), "enrichment": enrichment,
                "cache": cache, "fetched_at": row["fetched_at"], "expires_at": row["expires_at"]}

    def _start(self, poi_id: str, base: dict, force: bool = False) -> Future:
        with self._lock:
            running = self._inflight.get(poi_id)
            if running is not None and not running.done():
                return running
            future = self._pool.submit(self._curate, poi_id, base)
            self._inflight[poi_id] = future
            return future

    def _base_only(self, poi_id: str, base: dict) -> CuratedPlace:
        fetched = self._now().isoformat(timespec="seconds")
        stored = stored_record(base, fetched)
        records = stage2_standardise([stored])
        tax = stage3_taxonomy(records)  # rules only: no LLM inside the request budget
        return stage6_verify(stage5_unify(poi_id, stored, records, tax), records)

    def _curate(self, poi_id: str, base: dict) -> dict:
        now = self._now()
        fetched = now.isoformat(timespec="seconds")
        stored = stored_record(base, fetched)
        google = self.google
        enrichment = "done"
        if google is None:
            enrichment = "base_only"   # no GOOGLE_PLACES_API_KEY
        elif not self.cap.take():
            cached = self.store.get(poi_id)
            if cached is not None:  # over the cap: keep the richer cached record, look again in an hour
                cached["payload"]["_enrichment"] = "cap_reached"
                expires = (now + timedelta(hours=1)).isoformat(timespec="seconds")
                self.store.put(poi_id, cached["payload"], cached["requires_verification"], cached["completeness"],
                               cached["fetched_at"], expires)
                return self.store.get(poi_id)
            google, enrichment = None, "cap_reached"
        place, records, notes = run_pipeline(poi_id, stored, google, fetched, llm=self.llm,
                                             description=base.get("description"), wikidata=self.wikidata)
        for r in records:
            if r.source != "osm":  # our own record is already stored in the region file
                self.store.add_raw(poi_id, r.source, r.raw if isinstance(r.raw, dict) else {}, fetched)
        has_google = any(r.source == "google" for r in records)
        ttl = min(self.ttl_hours, self.ttl_contact, self.ttl_google if has_google else self.ttl_contact)
        if enrichment == "cap_reached":
            ttl = timedelta(hours=1)  # try again soon, the cap resets tomorrow
        payload = {**place.to_dict(), "_enrichment": enrichment, "_notes": notes}
        expires = (now + ttl).isoformat(timespec="seconds")
        self.store.put(poi_id, payload, place.requires_verification, place.completeness, fetched, expires)
        row = self.store.get(poi_id)
        return row
