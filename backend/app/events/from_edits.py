"""Trip events from the edits travellers already make, so the learning job sees real behaviour without extra calls:

  insert_stop                      -> stop_added
  remove_stop                      -> stop_removed
  mark_status completed | skipped  -> stop_visited | stop_skipped   (the app marks a stop completed on arrival)

Pure: the edit route stores what this returns. Other edits (reorder, durations, notes...) say nothing about liking a place.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

STATUS_EVENT = {"completed": "stop_visited", "skipped": "stop_skipped"}
OP_EVENT = {"insert_stop": "stop_added", "remove_stop": "stop_removed"}


def events_for_edit(op: dict, itinerary_id: str, ts: datetime, simulated: bool,
                    install_id: Optional[str] = None) -> list[dict]:
    name, poi_id = op.get("op"), op.get("poi_id")

    if not poi_id:
        return []

    kind = STATUS_EVENT.get(op.get("status") or "") if name == "mark_status" else OP_EVENT.get(name or "")

    if kind is None:
        return []

    payload = {"day": op["day"]} if op.get("day") is not None else {}

    if name == "remove_stop" and op.get("reason"):
        payload["reason"] = op["reason"]

    return [{"install_id": install_id or f"trip:{itinerary_id}", "type": kind, "itinerary_id": itinerary_id,
             "poi_key": poi_id, "ts": ts.replace(microsecond=0, tzinfo=None).isoformat(), "payload": payload,
             "simulated": simulated}]
