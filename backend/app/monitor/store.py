"""Proposals and manual closures: in memory, or in the orbis_proposals / orbis_closures tables.

The Postgres store follows ITINERARY_STORE (same DATABASE_URL, same fallback) so proposals live wherever the
itineraries live. Times are naive Kerala local times in Python; Postgres stores them with the +05:30 offset.
"""

from __future__ import annotations

import logging
import threading
from copy import deepcopy
from datetime import datetime
from typing import Callable, Optional, Protocol

from .config import IST

logger = logging.getLogger(__name__)


class ProposalNotFound(KeyError):
    pass


class ClosureNotFound(KeyError):
    pass


class MonitorStore(Protocol):
    def add_proposal(self, proposal: dict) -> None: ...
    def update_proposal(self, proposal: dict) -> None: ...
    def get_proposal(self, proposal_id: str) -> dict: ...
    def list_proposals(self, itinerary_id: Optional[str] = None, status: Optional[str] = None) -> list[dict]: ...
    def add_closure(self, closure: dict) -> None: ...
    def list_closures(self, region: Optional[str] = None) -> list[dict]: ...
    def delete_closure(self, closure_id: str) -> None: ...
    def decision_counts(self, source: str, since: Optional[str] = None) -> dict: ...
    def set_threshold_reset(self, kind: str, at: str) -> None: ...
    def threshold_resets(self) -> dict[str, str]: ...


def _created(p: dict) -> str:
    return p.get("created_at") or ""


class InMemoryMonitorStore:
    def __init__(self) -> None:
        self._proposals: dict[str, dict] = {}
        self._closures: dict[str, dict] = {}
        self._resets: dict[str, str] = {}
        self._lock = threading.Lock()

    def add_proposal(self, proposal: dict) -> None:
        with self._lock:
            self._proposals[proposal["id"]] = deepcopy(proposal)

    def update_proposal(self, proposal: dict) -> None:
        with self._lock:
            if proposal["id"] not in self._proposals:
                raise ProposalNotFound(proposal["id"])

            self._proposals[proposal["id"]] = deepcopy(proposal)

    def get_proposal(self, proposal_id: str) -> dict:
        with self._lock:
            if proposal_id not in self._proposals:
                raise ProposalNotFound(proposal_id)

            return deepcopy(self._proposals[proposal_id])

    def list_proposals(self, itinerary_id: Optional[str] = None, status: Optional[str] = None) -> list[dict]:
        with self._lock:
            rows = [
                deepcopy(p) for p in self._proposals.values()
                if (itinerary_id is None or p["itinerary_id"] == itinerary_id) and (status is None or p["status"] == status)
            ]

        return sorted(rows, key=_created)

    def add_closure(self, closure: dict) -> None:
        with self._lock:
            self._closures[closure["id"]] = dict(closure)

    def list_closures(self, region: Optional[str] = None) -> list[dict]:
        with self._lock:
            rows = [dict(c) for c in self._closures.values() if region is None or c["region"] == region]

        return sorted(rows, key=lambda c: (c["from_ts"], c["id"]))

    def delete_closure(self, closure_id: str) -> None:
        with self._lock:
            if self._closures.pop(closure_id, None) is None:
                raise ClosureNotFound(closure_id)

    def decision_counts(self, source: str, since: Optional[str] = None) -> dict:
        """Accepted and declined proposals of one source (all itineraries), decided after `since` when given."""

        after = None if since is None else datetime.fromisoformat(since)
        out = {"accepted": 0, "declined": 0}

        with self._lock:
            for p in self._proposals.values():
                if p["source"] != source or p["status"] not in out:
                    continue

                decided = p.get("decided_at")

                if after is not None and (not decided or datetime.fromisoformat(decided) <= after):
                    continue

                out[p["status"]] += 1

        return out

    def set_threshold_reset(self, kind: str, at: str) -> None:
        with self._lock:
            self._resets[kind] = at

    def threshold_resets(self) -> dict[str, str]:
        with self._lock:
            return dict(self._resets)


def _aware(value: Optional[str]) -> Optional[datetime]:
    return None if not value else datetime.fromisoformat(value).replace(tzinfo=IST)


def _local(value) -> Optional[str]:
    if value is None:
        return None

    if isinstance(value, datetime) and value.tzinfo is not None:
        value = value.astimezone(IST).replace(tzinfo=None)

    return value.isoformat() if isinstance(value, datetime) else str(value)


class PostgresMonitorStore:
    """orbis_proposals (payload = the whole proposal), orbis_closures and orbis_threshold_resets. Never run against a
    real database yet."""

    def __init__(self, dsn: str, connect: Optional[Callable] = None) -> None:
        import psycopg

        self._dsn = dsn
        self._connect = connect or psycopg.connect

    @staticmethod
    def _json(value):
        from psycopg.types.json import Jsonb

        return Jsonb(value)

    def _write(self, proposal: dict, insert: bool) -> None:
        params = (
            proposal["itinerary_id"], proposal["base_version"], proposal["status"], proposal["source"],
            proposal["severity"], proposal["signature"], self._json(proposal),
            _aware(proposal.get("created_at")), _aware(proposal.get("expires_at")), _aware(proposal.get("decided_at")),
            proposal["id"],
        )

        with self._connect(self._dsn) as conn:
            if insert:
                conn.execute(
                    "insert into orbis_proposals (itinerary_id, base_version, status, source, severity, signature, payload,"
                    " created_at, expires_at, decided_at, id) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    params,
                )
                return

            result = conn.execute(
                "update orbis_proposals set itinerary_id = %s, base_version = %s, status = %s, source = %s, severity = %s,"
                " signature = %s, payload = %s, created_at = %s, expires_at = %s, decided_at = %s where id = %s",
                params,
            )

            if getattr(result, "rowcount", 1) == 0:
                raise ProposalNotFound(proposal["id"])

    def add_proposal(self, proposal: dict) -> None:
        self._write(proposal, insert=True)

    def update_proposal(self, proposal: dict) -> None:
        self._write(proposal, insert=False)

    def get_proposal(self, proposal_id: str) -> dict:
        with self._connect(self._dsn) as conn:
            row = conn.execute("select payload from orbis_proposals where id = %s", (proposal_id,)).fetchone()

        if row is None:
            raise ProposalNotFound(proposal_id)

        return row[0]

    def list_proposals(self, itinerary_id: Optional[str] = None, status: Optional[str] = None) -> list[dict]:
        where, params = [], []

        if itinerary_id is not None:
            where.append("itinerary_id = %s")
            params.append(itinerary_id)

        if status is not None:
            where.append("status = %s")
            params.append(status)

        sql = "select payload from orbis_proposals"
        sql += (" where " + " and ".join(where)) if where else ""
        sql += " order by created_at"

        with self._connect(self._dsn) as conn:
            return [r[0] for r in conn.execute(sql, tuple(params)).fetchall()]

    def add_closure(self, closure: dict) -> None:
        with self._connect(self._dsn) as conn:
            conn.execute(
                "insert into orbis_closures (id, region, poi_id, from_ts, to_ts, reason, source)"
                " values (%s, %s, %s, %s, %s, %s, %s)",
                (closure["id"], closure["region"], closure["poi_id"], _aware(closure["from_ts"]), _aware(closure["to_ts"]),
                 closure.get("reason"), closure.get("source", "manual")),
            )

    def list_closures(self, region: Optional[str] = None) -> list[dict]:
        sql = "select id, region, poi_id, from_ts, to_ts, reason, source from orbis_closures"
        params: tuple = ()

        if region is not None:
            sql += " where region = %s"
            params = (region,)

        sql += " order by from_ts, id"

        with self._connect(self._dsn) as conn:
            rows = conn.execute(sql, params).fetchall()

        return [
            {"id": r[0], "region": r[1], "poi_id": r[2], "from_ts": _local(r[3]), "to_ts": _local(r[4]),
             "reason": r[5], "source": r[6]}
            for r in rows
        ]

    def delete_closure(self, closure_id: str) -> None:
        with self._connect(self._dsn) as conn:
            result = conn.execute("delete from orbis_closures where id = %s", (closure_id,))

            if getattr(result, "rowcount", 1) == 0:
                raise ClosureNotFound(closure_id)

    def decision_counts(self, source: str, since: Optional[str] = None) -> dict:
        sql = ("select status, count(*) from orbis_proposals where source = %s and status in ('accepted', 'declined')")
        params: list = [source]

        if since is not None:
            sql += " and decided_at > %s"
            params.append(_aware(since))

        sql += " group by status"

        with self._connect(self._dsn) as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()

        out = {"accepted": 0, "declined": 0}
        out.update({r[0]: int(r[1]) for r in rows if r[0] in out})
        return out

    def set_threshold_reset(self, kind: str, at: str) -> None:
        with self._connect(self._dsn) as conn:
            conn.execute(
                "insert into orbis_threshold_resets (kind, reset_at) values (%s, %s)"
                " on conflict (kind) do update set reset_at = excluded.reset_at",
                (kind, _aware(at)),
            )

    def threshold_resets(self) -> dict[str, str]:
        with self._connect(self._dsn) as conn:
            rows = conn.execute("select kind, reset_at from orbis_threshold_resets").fetchall()

        return {r[0]: _local(r[1]) for r in rows}


def make_monitor_store(itinerary_store_kind: str, dsn: Optional[str] = None) -> MonitorStore:
    """Postgres when the itineraries are in Postgres; memory otherwise (including memory_fallback)."""

    if itinerary_store_kind == "postgres" and dsn:
        return PostgresMonitorStore(dsn)

    return InMemoryMonitorStore()
