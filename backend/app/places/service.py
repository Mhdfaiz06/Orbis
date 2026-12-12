"""PlaceDetailsService: the curated record for one place, and the facts the planner uses (spec 6, spec 11).

Google is asked only through the triggers in policy.py (plan commit, day of travel, sheet open, refresh, user add),
only for the field groups that are missing or expired for that purpose (fields.py), and only within the monthly
budget (budget.py). Free sources (our data file, OpenStreetMap, Wikidata) are always used. Never blocks planning or a
sheet: a 3 s budget; past it the cached (or base) record is returned with enrichment="pending" and the run finishes in
the background. Concurrent requests for one place share one run (single flight). A place with no Google result near it
is remembered for 30 days (negative cache); after a budget refusal it is not retried for an hour.

What is kept from Google (the cached state `_google` in each payload): the place id (permanently), and the fields of
each group with the time they were fetched; a group past its TTL is "stale" (shown, marked, ranked below OSM and
Wikidata); past PLACES_GOOGLE_MAX_DAYS (at most 30) it is deleted. No review text is ever requested or stored, and the
raw audit table keeps only which Google fields came back, not their content.
"""

from __future__ import annotations

import copy
import logging
import os
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime, timedelta
from typing import Callable, Iterable, Optional

from . import policy
from .budget import Budget, MemoryLedger
from .facts import PlaceFacts, unify_place
from .fields import G1, GROUP_OF_FIELD, GROUPS, SEARCH_FIELDS, build_mask, search_tier_of
from .models import CONF_VERIFIED, CuratedPlace, completeness
from .pipeline import run_pipeline, stage2_standardise, stage3_taxonomy, stage5_unify, stage6_verify
from .planning_facts import PlanningFacts, apply_to_pois, planning_facts
from .sources import GooglePlaces, Wikidata, google_record, stored_record
from .taxonomy import LLMCall

logger = logging.getLogger(__name__)

BASE_TTL = timedelta(days=7)  # free sources are re-read weekly
# Fields recorded in the fact history (orbis_place_facts) and filled from it when this run's sources lack them.
HISTORY_FIELDS = ("name", "address", "phone", "website", "opening_hours", "entry_fee", "booking", "rating",
                  "rating_count", "price_level", "status", "maps_url", "category", "subcategory")
REFUSALS = ("budget_paused", "daily_cap", "budget_tight", "no_match")


def _env_float(name: str, default: float) -> float:
    try:
        return float((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


class PlaceDetailsService:
    def __init__(self, base_lookup: Callable[[str], dict], store, google: Optional[GooglePlaces] = None,
                 llm: Optional[LLMCall] = None, budget: Optional[Budget] = None,
                 clock: Callable[[], datetime] = datetime.now, budget_s: Optional[float] = None,
                 wikidata: Optional[Wikidata] = None, **_old) -> None:
        self.base_lookup = base_lookup
        self.store = store
        self.google = google
        self.llm = llm
        self.wikidata = wikidata
        self.budget = budget or Budget(MemoryLedger())
        self.clock = clock
        self.budget_s = budget_s if budget_s is not None else _env_float("PLACES_BUDGET_S", 3.0)
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="places")
        self._inflight: dict[str, Future] = {}
        self._lock = threading.Lock()
        self.on_closed: Optional[Callable[[str, str], None]] = None  # (poi_id, status) -> the monitor's closure

    # -- public -----------------------------------------------------------------------------------------------------
    def get(self, poi_id: str, max_age: Optional[timedelta] = None, trigger: str = policy.SHEET_OPEN,
            today: bool = False) -> dict:
        """{"place", "stale", "enrichment", "cache", "fetched_at", "expires_at"}. KeyError for an unknown poi_id."""

        now = self._now()
        row = self.store.get(poi_id)
        if row and not self._needs_run(row, now, trigger, today, max_age):
            return self._answer(row, now, cache="hit", enrichment=row["payload"].get("_enrichment", "done"))

        base = self.base_lookup(poi_id)  # KeyError when the place does not exist
        future = self._start(poi_id, base, trigger, today)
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
        """"Refresh details": all display groups now, or the reason it was refused (rate_limited, budget_paused,
        daily_cap, budget_tight, no_key, no_match). Refused answers carry the saved record."""

        base = self.base_lookup(poi_id)
        row = self.store.get(poi_id)
        reason = self.refresh_state(poi_id, row)["reason"]
        if reason is not None:
            answer = (self._answer(row, self._now(), "hit", row["payload"].get("_enrichment", "done")) if row
                      else self.get(poi_id))
            return {**answer, "refused": reason}
        row = self._start(poi_id, base, policy.REFRESH, False, force=True).result(timeout=max(30.0, self.budget_s))
        enrichment = row["payload"].get("_enrichment", "done")
        out = self._answer(row, self._now(), cache="miss", enrichment=enrichment)
        return {**out, "refused": enrichment if enrichment in REFUSALS else None}

    def refresh_state(self, poi_id: str, row: Optional[dict] = None) -> dict:
        """The Refresh button: {"state": ready | rate_limited | paused | no_key, "reason", "retry_in_min"}."""
        if self.google is None:
            return {"state": "no_key", "reason": "no_key", "retry_in_min": None}
        row = row if row is not None else self.store.get(poi_id)
        state = (row or {}).get("payload", {}).get("_google") or {}
        now = self._now()
        last = state.get("refreshed_at")
        if last:
            wait = timedelta(minutes=policy.REFRESH_EVERY_MIN) - (now - datetime.fromisoformat(last))
            if wait > timedelta(0):
                return {"state": "rate_limited", "reason": "rate_limited", "retry_in_min": int(wait.total_seconds() // 60) + 1}
        _, tier = build_mask(policy.groups_for(policy.REFRESH))
        refused = self.budget.would_refuse(tier, policy.REFRESH)
        if refused is not None:
            return {"state": "paused", "reason": refused, "retry_in_min": None}
        return {"state": "ready", "reason": None, "retry_in_min": None}

    def prefetch(self, poi_ids: Iterable[str], trigger: str, today: bool = False) -> list[str]:
        """Start background runs for these places (deduplicated) where the purpose needs something; never waits.
        Returns the ids started. Used on plan commit (the plan's stops) and when navigation starts (today's stops)."""
        if self.google is None:
            return []
        started, now = [], self._now()
        for poi_id in dict.fromkeys(poi_ids):
            row = self.store.get(poi_id)
            if row is not None and not self._needs_run(row, now, trigger, today, None):
                continue
            try:
                base = self.base_lookup(poi_id)
            except KeyError:
                continue
            self._start(poi_id, base, trigger, today)
            started.append(poi_id)
        return started

    def facts(self, poi_id: str) -> PlaceFacts:
        """Merged facts with per-field source and age, from what is stored. Never calls Google."""
        base = self.base_lookup(poi_id)
        return unify_place(poi_id, self.store.get(poi_id), base, self._now())

    def planning(self, pois: list[dict]) -> tuple[list[dict], dict[str, str], dict[str, dict]]:
        """The planner's view (planning_facts.py): POIs with the stored facts applied, the excluded ids with their
        reason, and the facts per place. Reads only what is stored: never calls Google."""
        now = self._now()
        by_id: dict[str, PlanningFacts] = {}
        for poi in pois:
            row = self.store.get(poi["poi_id"])
            if row is None:
                continue
            by_id[poi["poi_id"]] = planning_facts(unify_place(poi["poi_id"], row, poi, now), poi)
        new, excluded = apply_to_pois(pois, by_id)
        return new, excluded, {k: v.to_dict() for k, v in by_id.items()}

    def wait_idle(self, timeout: float = 10.0) -> None:
        """Tests: wait for background runs to finish."""
        with self._lock:
            futures = list(self._inflight.values())
        for f in futures:
            f.result(timeout=timeout)

    def sweep(self) -> int:
        """Delete Google content past the terms maximum from every stored place (run daily by the monitor loop)."""
        ids = getattr(self.store, "ids", lambda: [])()
        now, purged = self._now(), 0
        purge_facts = getattr(self.store, "purge_facts", None)
        if purge_facts is not None:
            purged += purge_facts(now.isoformat(timespec="seconds"))
        for poi_id in ids:
            row = self.store.get(poi_id)
            state = (row or {}).get("payload", {}).get("_google")
            if not state:
                continue
            clean = policy.purge(state, now)
            if clean.get("groups") != state.get("groups"):
                row["payload"]["_google"] = clean
                self.store.put(poi_id, row["payload"], row["requires_verification"], row["completeness"],
                               row["fetched_at"], row["expires_at"])
                purged += 1
        return purged

    def sweep_daily(self) -> int:
        """sweep() at most once a real day (called after every monitor step)."""
        today = datetime.now().date().isoformat()
        if getattr(self, "_swept", None) == today:
            return 0
        self._swept = today
        try:
            return self.sweep()
        except Exception as e:  # a failed sweep is retried tomorrow; it must not stop the monitor
            logger.warning("place sweep failed: %s", e)
            return 0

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
        record = getattr(self.store, "record_facts", None)
        if record is not None and action == "edit":  # a checked value is kept for good
            record(poi_id, [{"field": k, "source": "review", "value": v, "fetched_at": at, "seen_at": at}
                            for k, v in fields.items() if k in HISTORY_FIELDS and v not in (None, "", [], {})])
        return self._answer(self.store.get(poi_id), self._now(), cache="hit", enrichment="done")

    def usage(self) -> dict:
        """The month's Google budget; "google_places" keeps the old shape (high tier, this month) for the console."""
        status = self.budget.status()
        high = status["tiers"][0]
        return {"google_places": {"counter": "google_places_high_month", "used": high["used"], "limit": high["cap"],
                                  "left": max(0, high["cap"] - high["used"])},
                "budget": status, "google_configured": self.google is not None, "llm_configured": self.llm is not None}

    # -- internals ----------------------------------------------------------------------------------------------------
    def _now(self) -> datetime:
        return self.clock().replace(microsecond=0)

    def _needs_run(self, row: dict, now: datetime, trigger: str, today: bool, max_age: Optional[timedelta]) -> bool:
        """Whether this purpose needs a run: free sources past their week, a fresher record asked for, or Google
        groups missing/expired that may be asked for now."""
        if max_age is not None and now - datetime.fromisoformat(row["fetched_at"]) > max_age:
            return True
        if now >= datetime.fromisoformat(row["payload"].get("_base_expires") or row["expires_at"]):
            return True
        if self.google is None:
            return False
        state = policy.purge(row["payload"].get("_google") or {}, now)
        if policy.blocked(state, now):
            return False
        return bool(policy.missing(state, policy.groups_for(trigger), now, today))

    def _answer(self, row: dict, now: datetime, cache: str, enrichment: str) -> dict:
        place = {k: v for k, v in row["payload"].items() if not k.startswith("_")}
        stale = now >= datetime.fromisoformat(row["expires_at"]) or any(
            p.get("stale") for p in (place.get("provenance") or {}).values())
        return {"place": place, "stale": stale, "enrichment": enrichment, "cache": cache,
                "fetched_at": row["fetched_at"], "expires_at": row["expires_at"]}

    def _start(self, poi_id: str, base: dict, trigger: str, today: bool, force: bool = False) -> Future:
        with self._lock:
            running = self._inflight.get(poi_id)
            if running is not None and not running.done():
                return running  # single flight: concurrent requests for one place share one run
            future = self._pool.submit(self._curate, poi_id, base, trigger, today, force)
            self._inflight[poi_id] = future
            return future

    def _base_only(self, poi_id: str, base: dict) -> CuratedPlace:
        fetched = self._now().isoformat(timespec="seconds")
        stored = stored_record(base, fetched)
        records = stage2_standardise([stored])
        tax = stage3_taxonomy(records)  # rules only: no LLM inside the request budget
        return stage6_verify(stage5_unify(poi_id, stored, records, tax), records)

    def _google_step(self, poi_id: str, base: dict, state: dict, trigger: str, today: bool, force: bool,
                     now: datetime) -> tuple[dict, str, list[str]]:
        """Ask Google for what this purpose needs, within policy and budget. Returns (state, enrichment, notes)."""
        notes: list[str] = []
        at = now.isoformat(timespec="seconds")
        wanted = policy.groups_for(trigger)
        need = list(wanted) if force else policy.missing(state, wanted, now, today)
        if not need:
            return state, "done", notes
        why = None if force else policy.blocked(state, now)
        if why:
            return state, why, notes
        place_id = state.get("place_id") or base.get("google_place_id")
        if not place_id:
            if not force and state.get("none_until") and now < datetime.fromisoformat(state["none_until"]):
                return state, "no_match", notes
            started = time.monotonic()
            tier = search_tier_of(SEARCH_FIELDS)
            try:
                place_id = self.google.find_id(base.get("name") or "", base["latitude"], base["longitude"])
            except Exception as e:  # network, quota: logged, the place keeps what it has
                self.budget.log(None, "G0", tier, trigger, "error", int((time.monotonic() - started) * 1000))
                logger.warning("Google Text Search failed for %r: %s", base.get("name"), e)
                return state, "done", [f"google: {type(e).__name__}"]
            self.budget.log(place_id, "G0", tier, trigger, "ok" if place_id else "no_match",
                            int((time.monotonic() - started) * 1000))
            if not place_id:
                state["none_until"] = (now + timedelta(days=policy.NO_MATCH_DAYS)).isoformat(timespec="seconds")
                return state, "no_match", ["google: no result within 300 m"]
            state["place_id"] = place_id
        fields, tier = build_mask(need, current_hours=today and "G2" in need)
        groups = ",".join(sorted(need))
        refused = self.budget.take(tier, trigger)
        if refused is not None:
            self.budget.log(place_id, groups, tier, trigger, f"refused:{refused}")
            state["retry_after"] = (now + policy.REFUSED_RETRY).isoformat(timespec="seconds")
            state["refused"] = refused
            return state, refused, notes
        started = time.monotonic()
        try:
            payload = self.google.details(place_id, fields)
        except Exception as e:
            self.budget.log(place_id, groups, tier, trigger, "error", int((time.monotonic() - started) * 1000))
            logger.warning("Google Place Details failed for %s: %s", place_id, e)
            return state, "done", [f"google: {type(e).__name__}"]
        self.budget.log(place_id, groups, tier, trigger, "ok", int((time.monotonic() - started) * 1000))
        kept = dict(state.get("fields") or {})
        for g in need:  # a requested group is replaced as a whole: a field Google no longer has goes away
            for f in GROUPS[g]:
                kept.pop(f, None)
        for f, v in payload.items():
            if f in GROUP_OF_FIELD or f == "currentOpeningHours":
                kept[f] = v
        state["fields"] = kept
        state["groups"] = {**(state.get("groups") or {}), **{g: at for g in need}}
        if today and "G2" in need:
            state["today_hours_at"] = at
        if trigger == policy.REFRESH:
            state["refreshed_at"] = at
        state.pop("retry_after", None)
        state.pop("refused", None)
        self.store.add_raw(poi_id, "google", {"id": place_id, "fields": sorted(payload), "groups": sorted(need)}, at)
        return state, "done", notes

    def _google_records(self, state: dict, now: datetime) -> list:
        """The cached Google fields as SourceRecords: one with the fresh groups, one with the stale ones. Both carry
        the identity (name, location) so stage 4 can match them; _mark_provenance labels each value by its own group."""
        fields = state.get("fields") or {}
        if not state.get("place_id") or ("displayName" not in fields and "location" not in fields):
            return []
        identity = {"id": state["place_id"], **{k: fields[k] for k in ("displayName", "location") if k in fields}}
        fresh, stale = dict(identity), dict(identity)
        groups = state.get("groups") or {}
        for f, v in fields.items():
            g = GROUP_OF_FIELD.get(f)
            if g is None or g not in groups or f in identity:
                continue
            (fresh if policy.fresh(state, g, now) else stale)[f] = v
        out = []
        g1_fresh = policy.fresh(state, G1, now)
        for payload, name, keep in ((fresh, "google", g1_fresh), (stale, "google_stale", not g1_fresh)):
            if set(payload) - set(identity) or keep:
                rec = google_record(payload, groups.get(G1) or now.isoformat(timespec="seconds"))
                rec.source = name
                out.append(rec)
        return out

    def _curate(self, poi_id: str, base: dict, trigger: str = policy.SHEET_OPEN, today: bool = False,
                force: bool = False) -> dict:
        now = self._now()
        fetched = now.isoformat(timespec="seconds")
        cached = self.store.get(poi_id)
        state = policy.purge(copy.deepcopy((cached or {}).get("payload", {}).get("_google") or {}), now)
        notes: list[str] = []
        if self.google is None:
            enrichment = "base_only"   # no GOOGLE_PLACES_API_KEY
        else:
            state, enrichment, notes = self._google_step(poi_id, base, state, trigger, today, force, now)
        stored = stored_record(base, fetched)
        if state.get("matched") and state.get("place_id"):
            stored.google_place_id = state["place_id"]  # matched once by name and place: later partial fetches match by id
        extra = self._google_records(state, now)
        place, records, more = run_pipeline(poi_id, stored, None, fetched, llm=self.llm,
                                            description=base.get("description"), wikidata=self.wikidata, extra=extra)
        notes += more
        for r in records:
            if r.source == "wikidata":
                self.store.add_raw(poi_id, r.source, r.raw if isinstance(r.raw, dict) else {}, fetched)
        if any(d.get("source") in ("google", "google_stale") and d.get("decision") in ("accept", "ambiguous")
               for d in place.match_log):
            state["matched"] = True
        self._mark_provenance(place, state, now)
        self._from_history(poi_id, place, now)
        self._remember(poi_id, place, state, now)
        payload = {**place.to_dict(), "_enrichment": enrichment, "_notes": notes, "_google": state,
                   "_base_expires": (now + BASE_TTL).isoformat(timespec="seconds")}
        expires = self._expires(state, now)
        self.store.put(poi_id, payload, place.requires_verification, place.completeness, fetched, expires)
        before = ((cached or {}).get("payload") or {}).get("status")
        if place.status in ("CLOSED_PERMANENTLY",) and before != place.status and self.on_closed is not None:
            try:
                self.on_closed(poi_id, place.status)
            except Exception as e:  # the monitor link must never break a place lookup
                logger.warning("closure hand-off failed for %s: %s", poi_id, e)
        return self.store.get(poi_id)

    def _remember(self, poi_id: str, place: CuratedPlace, state: dict, now: datetime) -> None:
        """Every value this run holds goes into the fact history: the store keeps what it learns. Google values carry
        their terms expiry (fetched + 30 days at most) and are purged after it; other sources are kept."""
        record = getattr(self.store, "record_facts", None)
        if record is None:
            return
        seen = now.isoformat(timespec="seconds")
        rows = []
        for name in HISTORY_FIELDS:
            value = getattr(place, name, None)
            p = place.provenance.get(name)
            if value in (None, "", [], {}) or not p or p.get("history"):
                continue
            row = {"field": name, "source": p["source"], "value": value, "fetched_at": p.get("fetched_at"), "seen_at": seen}
            if p["source"] == "google":
                fetched = datetime.fromisoformat(p.get("fetched_at") or seen)
                row["expires_at"] = (fetched + timedelta(days=policy.max_days())).isoformat(timespec="seconds")
            rows.append(row)
        try:
            record(poi_id, rows)
        except Exception as e:  # history helps later runs; it must never break this one
            logger.warning("fact history not saved for %s: %s", poi_id, e)

    def _from_history(self, poi_id: str, place: CuratedPlace, now: datetime) -> None:
        """Fill what this run's sources did not give (a source failed or was off) from earlier runs, without any call.
        Google rows are not used here (the Google state carries them, with their own staleness)."""
        latest = getattr(self.store, "latest_facts", None)
        if latest is None:
            return
        try:
            known = latest(poi_id, now.isoformat(timespec="seconds"))
        except Exception as e:
            logger.warning("fact history not read for %s: %s", poi_id, e)
            return
        for name in HISTORY_FIELDS:
            row = known.get(name)
            if row is None or row["source"] == "google" or getattr(place, name, None) not in (None, "", [], {}):
                continue
            place.set(name, row["value"], row["source"], row.get("fetched_at") or row["last_seen"])
            place.provenance[name]["history"] = True  # learned earlier, reused without a call
        place.completeness = completeness(place)

    def _mark_provenance(self, place: CuratedPlace, state: dict, now: datetime) -> None:
        """google_stale -> source google + stale; every Google fact gets its own group's expiry and staleness, so a
        stale value is never shown as fresh."""
        for name, p in place.provenance.items():
            if p.get("source") == "google_stale":
                p["source"], p["stale"] = "google", True
            if p.get("source") == "google" and name in policy.FIELD_GROUP:
                g = policy.FIELD_GROUP[name]
                p["expires_at"] = policy.group_expires(state, g)
                p["fetched_at"] = (state.get("groups") or {}).get(g, p.get("fetched_at"))
                if not policy.fresh(state, g, now):
                    p["stale"] = True

    def _expires(self, state: dict, now: datetime) -> str:
        """When this record next needs a look: the earliest expiry of the display groups held, else in a week."""
        ends = [policy.group_expires(state, g) for g in policy.groups_for(policy.SHEET_OPEN) if g in (state.get("groups") or {})]
        ends = [e for e in ends if e]
        if state.get("retry_after"):
            ends.append(state["retry_after"])
        return min(ends) if ends else (now + BASE_TTL).isoformat(timespec="seconds")
