"""Trips and members (orbis_trips, orbis_members). Member tokens are stored only as SHA-256 hashes."""

from __future__ import annotations

import threading
from datetime import date, datetime
from typing import Callable, Optional, Protocol


class TripNotFound(LookupError):
    pass


class MemberNotFound(LookupError):
    pass


class TripStore(Protocol):
    def add_trip(self, trip: dict) -> None: ...
    def get_trip(self, code: str) -> dict: ...
    def set_head(self, code: str, itinerary_id: str) -> None: ...
    def add_member(self, member: dict) -> None: ...
    def members(self, code: str) -> list[dict]: ...
    def update_preferences(self, code: str, member_id: str, preferences: dict) -> dict: ...


class InMemoryTripStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._trips: dict[str, dict] = {}
        self._members: dict[str, dict] = {}

    def add_trip(self, trip: dict) -> None:
        with self._lock:
            if trip["trip_code"] in self._trips:
                raise ValueError(f"Trip code {trip['trip_code']} is taken.")
            self._trips[trip["trip_code"]] = dict(trip)

    def get_trip(self, code: str) -> dict:
        with self._lock:
            if code not in self._trips:
                raise TripNotFound(code)
            return dict(self._trips[code])

    def set_head(self, code: str, itinerary_id: str) -> None:
        with self._lock:
            if code not in self._trips:
                raise TripNotFound(code)
            self._trips[code]["head_itinerary_id"] = itinerary_id

    def add_member(self, member: dict) -> None:
        with self._lock:
            if member["trip_code"] not in self._trips:
                raise TripNotFound(member["trip_code"])
            self._members[member["member_id"]] = dict(member)

    def members(self, code: str) -> list[dict]:
        with self._lock:
            rows = [dict(m) for m in self._members.values() if m["trip_code"] == code]
        return sorted(rows, key=lambda m: (m["created_at"], m["member_id"]))

    def update_preferences(self, code: str, member_id: str, preferences: dict) -> dict:
        with self._lock:
            member = self._members.get(member_id)
            if member is None or member["trip_code"] != code:
                raise MemberNotFound(member_id)
            member["preferences"] = dict(preferences)
            return dict(member)


def _text(value) -> str:
    return value.isoformat() if isinstance(value, (date, datetime)) else str(value)


class PostgresTripStore:
    """Not run against a real database yet (same status as the other Postgres stores)."""

    def __init__(self, dsn: str, connect: Optional[Callable] = None) -> None:
        import psycopg

        self._dsn = dsn
        self._connect = connect or psycopg.connect

    @staticmethod
    def _json(value):
        from psycopg.types.json import Jsonb

        return Jsonb(value)

    def add_trip(self, trip: dict) -> None:
        with self._connect(self._dsn) as conn:
            conn.execute(
                "insert into orbis_trips (trip_code, name, region, start_date, days, head_itinerary_id, created_at)"
                " values (%s, %s, %s, %s, %s, %s, %s)",
                (trip["trip_code"], trip["name"], trip["region"], trip["start_date"], trip["days"],
                 trip.get("head_itinerary_id"), trip["created_at"]),
            )

    def get_trip(self, code: str) -> dict:
        with self._connect(self._dsn) as conn:
            row = conn.execute(
                "select trip_code, name, region, start_date, days, head_itinerary_id, created_at from orbis_trips"
                " where trip_code = %s", (code,)).fetchone()

        if row is None:
            raise TripNotFound(code)

        keys = ("trip_code", "name", "region", "start_date", "days", "head_itinerary_id", "created_at")
        trip = dict(zip(keys, row))
        trip["start_date"], trip["created_at"] = _text(trip["start_date"]), _text(trip["created_at"])
        return trip

    def set_head(self, code: str, itinerary_id: str) -> None:
        with self._connect(self._dsn) as conn:
            result = conn.execute("update orbis_trips set head_itinerary_id = %s where trip_code = %s", (itinerary_id, code))

            if result.rowcount == 0:
                raise TripNotFound(code)

    def add_member(self, member: dict) -> None:
        with self._connect(self._dsn) as conn:
            conn.execute(
                "insert into orbis_members (member_id, trip_code, display_name, role, token_hash, preferences, created_at)"
                " values (%s, %s, %s, %s, %s, %s, %s)",
                (member["member_id"], member["trip_code"], member["display_name"], member["role"],
                 member["token_hash"], self._json(member["preferences"]), member["created_at"]),
            )

    def members(self, code: str) -> list[dict]:
        with self._connect(self._dsn) as conn:
            rows = conn.execute(
                "select member_id, trip_code, display_name, role, token_hash, preferences, created_at from orbis_members"
                " where trip_code = %s order by created_at, member_id", (code,)).fetchall()

        keys = ("member_id", "trip_code", "display_name", "role", "token_hash", "preferences", "created_at")
        return [{**dict(zip(keys, r)), "created_at": _text(r[6])} for r in rows]

    def update_preferences(self, code: str, member_id: str, preferences: dict) -> dict:
        with self._connect(self._dsn) as conn:
            result = conn.execute("update orbis_members set preferences = %s where member_id = %s and trip_code = %s",
                                  (self._json(preferences), member_id, code))

            if result.rowcount == 0:
                raise MemberNotFound(member_id)

        return next(m for m in self.members(code) if m["member_id"] == member_id)


def make_trip_store(itinerary_store_kind: str, dsn: Optional[str] = None) -> TripStore:
    if itinerary_store_kind == "postgres" and dsn:
        return PostgresTripStore(dsn)

    return InMemoryTripStore()
