"""Fetch Google Place Details signals ahead of time and cache them with a 30-day expiry (M1).

A manual tool: never run it from the app or a scheduler. Without --fetch it only lists what it would fetch.
Each fetched place is one Place Details call at the Enterprise SKU (rating fields), counted in the shared Places
ledger: PLACES_MONTHLY_CAP_HIGH (default 700 a month, Google's free quota is 1,000), PLACES_DAILY_CAP, and refused
once the month passes PLACES_TIGHT_PCT. --max limits one run.

Usage:
    python scripts/fetch_signals.py --region munnar --max 100            # dry run (default)
    python scripts/fetch_signals.py --region munnar --max 20 --fetch     # real calls, budgeted
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.services.poi_repository import POIDataError, load_region_pois  # noqa: E402
from backend.app.signals import (  # noqa: E402
    DEFAULT_SNAPSHOT_PATH,
    DEFAULT_TTL_DAYS,
    JsonSignalStore,
    SignalStore,
    SignalStoreError,
    make_signal_store_with_status,
    resolve_poi_key,
)
from fetch_engine import config  # noqa: E402
from fetch_engine.enrichment.climate_hazard import (  # noqa: E402
    MUNNAR_SEASONALITY_METADATA,
    build_poi_season_rows,
)
from fetch_engine.sources.google_source import (  # noqa: E402
    fetch_place_details,
    parse_place_signal_payload,
)
from fetch_engine.sources.places_cap import make_places_daily_cap  # noqa: E402
from fetch_engine.sources.google_source import SIGNAL_FIELD_MASK  # noqa: E402
from backend.app.places.fields import tier_of  # noqa: E402

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _valid_google_place_id(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def load_region_poi_records(
    region: str,
    *,
    pois_path: Optional[Path] = None,
    use_db: bool = False,
) -> list[dict]:
    """Load POI records for a region from explicit JSON, Postgres ``fetched_pois``, or ``data/<region>_pois.json``."""

    if pois_path is not None:
        raw = json.loads(Path(pois_path).read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError(f"POI JSON {pois_path} must be a list.")
        return [dict(item) for item in raw]

    if use_db and (os.getenv("DATABASE_URL") or "").strip():
        from fetch_engine.db import _connect

        sql = (
            "SELECT poi_key, name, google_place_id FROM fetched_pois "
            "WHERE region = %s ORDER BY poi_key"
        )
        with _connect() as conn, conn.cursor() as cur:
            cur.execute(sql, (region,))
            rows = cur.fetchall()
        return [{"poi_key": r[0], "name": r[1], "google_place_id": r[2]} for r in rows]

    default_path = REPO_ROOT / "data" / f"{region}_pois.json"
    if not default_path.exists():
        raise FileNotFoundError(
            f"POI file {default_path} not found. Provide --pois or generate {default_path} first."
        )
    raw = json.loads(default_path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"POI JSON {default_path} must be a list.")
    return [dict(item) for item in raw]


def _resolve_places_fetcher(
    places_client: Any = None,
    api_key: Optional[str] = None,
) -> Callable[[str], dict[str, Any]]:
    if places_client is None:
        return lambda place_id: fetch_place_details(place_id, api_key=api_key)
    if callable(places_client):
        return lambda place_id: parse_place_signal_payload(places_client(place_id))
    if hasattr(places_client, "details"):
        return lambda place_id: parse_place_signal_payload(places_client.details(place_id))
    raise TypeError("places_client must be callable or provide .details(place_id).")


def run_fetch_signals(
    region: str,
    *,
    pois: Optional[list[dict]] = None,
    pois_path: Optional[Path] = None,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
    places_client: Any = None,
    api_key: Optional[str] = None,
    max_calls: int = 100,
    sleep_s: float = 0.2,
    ttl_days: int = DEFAULT_TTL_DAYS,
    dry_run: bool = False,
    use_db: bool = False,
    snapshot_store: Optional[SignalStore] = None,
    db_store: Optional[SignalStore] = None,
    daily_cap: Any = None,
    usage_store: Any = None,
    usage_path: Optional[Path] = None,
    daily_cap_limit: Optional[int] = None,
    clock: Callable[[], datetime] = _utc_now,
    sleeper: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Fetch external Place Details signals for POIs with ``google_place_id`` and store them safely."""

    if max_calls < 0:
        raise ValueError("--max must be >= 0.")
    if sleep_s < 0:
        raise ValueError("--sleep must be >= 0.")

    cap = daily_cap or make_places_daily_cap(
        tier=tier_of(SIGNAL_FIELD_MASK.split(",")),  # rating fields bill at Enterprise, in the shared Places ledger
        usage_store=usage_store,
        usage_path=usage_path,
        limit=daily_cap_limit,
        today=lambda: clock().date(),
        use_db=use_db,
    )

    records = pois if pois is not None else load_region_poi_records(region, pois_path=pois_path, use_db=use_db)

    eligible: list[tuple[str, Optional[str], str, str]] = []
    skipped = 0
    for rec in records:
        place_id = _valid_google_place_id(rec.get("google_place_id"))
        if not place_id:
            skipped += 1
            continue
        poi_key = resolve_poi_key(rec)
        poi_id = rec.get("poi_id") if isinstance(rec.get("poi_id"), str) and rec.get("poi_id").strip() else None
        name = str(rec.get("name") or poi_key)
        eligible.append((poi_key, poi_id, name, place_id))

    selected = eligible[:max_calls]
    summary: dict[str, Any] = {
        "region": region,
        "total_pois": len(records),
        "eligible_with_google_place_id": len(eligible),
        "selected_for_fetch": len(selected),
        "skipped_no_google_place_id": skipped,
        "written": 0,
        "errors": 0,
        "dry_run": dry_run,
        "daily_cap_reached": False,
        "daily_cap": cap.status(),
        "plan": [
            {"poi_key": k, "name": n, "google_place_id": gp}
            for k, _, n, gp in selected
        ],
    }

    if dry_run or not selected:
        return summary

    fetcher = _resolve_places_fetcher(places_client=places_client, api_key=api_key)
    json_store = snapshot_store or JsonSignalStore(snapshot_path, clock=clock)
    extra_db_store = db_store
    if extra_db_store is None and (use_db or (os.getenv("ITINERARY_STORE") or "").strip().lower() == "postgres"):
        candidate_store, kind, _ = make_signal_store_with_status(store="postgres", snapshot_path=snapshot_path)
        if kind == "postgres":
            extra_db_store = candidate_store

    for idx, (poi_key, poi_id, name, place_id) in enumerate(selected):
        if not cap.take():
            logger.warning("PLACES_DAILY_CAP (%d) reached; stopping fetch_signals.", cap.limit)
            summary["daily_cap_reached"] = True
            summary["stopped_reason"] = "daily_cap_reached"
            break
        try:
            details = fetcher(place_id)
            now = clock()
            row: dict[str, Any] = {
                "poi_key": poi_key,
                "name": name,
                "source": "google",
                "rating": details.get("rating"),
                "rating_count": details.get("rating_count"),
                "price_level": details.get("price_level"),
                "fetched_at": now.astimezone(timezone.utc).isoformat(timespec="seconds"),
                "expires_at": (now + timedelta(days=ttl_days)).astimezone(timezone.utc).isoformat(timespec="seconds"),
            }
            if poi_id and poi_id != poi_key:
                row["poi_id"] = poi_id

            json_store.upsert(row)
            if extra_db_store is not None:
                extra_db_store.upsert(row)
            summary["written"] += 1
        except (ValueError, SignalStoreError, KeyError, TypeError) as exc:
            logger.warning("Skipping invalid signal payload for %s (%s): %s", poi_key, name, exc)
            summary["errors"] += 1
        except Exception as exc:
            logger.warning("Failed fetching signals for %s (%s): %s", poi_key, name, exc)
            summary["errors"] += 1

        if idx < len(selected) - 1 and sleep_s > 0:
            sleeper(sleep_s)

    summary["daily_cap"] = cap.status()
    return summary


def populate_season_signals(
    region: str,
    *,
    pois: Optional[list[dict]] = None,
    pois_path: Optional[Path] = None,
    data_dir: Optional[Path] = None,
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
    ttl_days: int = DEFAULT_TTL_DAYS,
    use_db: bool = False,
    snapshot_store: Optional[JsonSignalStore] = None,
    db_store: Optional[SignalStore] = None,
    clock: Callable[[], datetime] = _utc_now,
) -> dict[str, Any]:
    """Populate monthly hazard and seasonal demand rows into the snapshot (offline, no guessed ratings)."""

    resolved_data_dir = Path(data_dir) if data_dir is not None else REPO_ROOT / "data"
    if pois is not None:
        records = [dict(item) for item in pois]
    elif pois_path is not None:
        records = load_region_poi_records(region, pois_path=pois_path, use_db=False)
    else:
        try:
            records = load_region_pois(region, resolved_data_dir)
        except POIDataError:
            records = load_region_poi_records(region, use_db=use_db)

    json_store = snapshot_store or JsonSignalStore(snapshot_path, clock=clock)
    extra_db_store = db_store
    if extra_db_store is None and (use_db or (os.getenv("ITINERARY_STORE") or "").strip().lower() == "postgres"):
        candidate_store, kind, _ = make_signal_store_with_status(store="postgres", snapshot_path=snapshot_path)
        if kind == "postgres":
            extra_db_store = candidate_store

    if region.strip().lower() == "munnar":
        json_store.set_metadata(MUNNAR_SEASONALITY_METADATA)

    now = clock()
    expires = now + timedelta(days=ttl_days)
    written = 0

    for poi in records:
        poi_key = resolve_poi_key(poi)
        poi_id = poi.get("poi_id") if isinstance(poi.get("poi_id"), str) and poi.get("poi_id").strip() else None
        season_rows, season_note = build_poi_season_rows(poi, region, data_dir=resolved_data_dir)
        existing = json_store.get(poi_key)

        row: dict[str, Any] = {
            "poi_key": poi_key,
            "name": str(poi.get("name") or poi_key),
            "source": existing["source"] if existing and existing.get("source") == "google" else "web",
            "rating": existing.get("rating") if existing else None,
            "rating_count": existing.get("rating_count") if existing else None,
            "price_level": existing.get("price_level") if existing else None,
            "season_note": season_note,
            "season": season_rows,
            "fetched_at": existing["fetched_at"] if existing and existing.get("source") == "google" else now.astimezone(timezone.utc).isoformat(timespec="seconds"),
            "expires_at": existing["expires_at"] if existing and existing.get("source") == "google" else expires.astimezone(timezone.utc).isoformat(timespec="seconds"),
        }
        if poi_id and poi_id != poi_key:
            row["poi_id"] = poi_id

        json_store.upsert(row)
        if extra_db_store is not None:
            extra_db_store.upsert(row)
        written += 1

    return {"region": region, "total_pois": len(records), "season_written": written}


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch cached Google Place Details signals (M1)")
    parser.add_argument("--region", default="munnar", help=f"region name (preset: {sorted(config.REGIONS)})")
    parser.add_argument("--pois", type=Path, default=None, help="optional POI JSON path")
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT_PATH, help="output snapshot JSON path")
    parser.add_argument("--max", dest="max_calls", type=int, default=100, help="max Google Place Details calls per run")
    parser.add_argument("--sleep", dest="sleep_s", type=float, default=0.2, help="delay in seconds between API calls")
    parser.add_argument("--ttl-days", type=int, default=DEFAULT_TTL_DAYS, help="signal expiry in days (default: 30)")
    parser.add_argument("--dry-run", action="store_true", default=True,
                        help="list POIs that would be fetched without calling APIs or writing files (the default)")
    parser.add_argument("--fetch", action="store_true",
                        help="really call Google Place Details (Enterprise SKU: each call counts against "
                             "PLACES_MONTHLY_CAP_HIGH, default 700 a month, and PLACES_DAILY_CAP)")
    parser.add_argument("--season", action="store_true", help="also write monthly climate hazard and seasonal demand blocks")
    parser.add_argument("--db", action="store_true", help="read/write Postgres tables when DATABASE_URL is configured")
    parser.add_argument("--usage-file", type=Path, default=None, help="optional shared daily usage JSON path")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    args.dry_run = not args.fetch  # a manual tool: nothing is called unless --fetch is given

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

    try:
        summary = run_fetch_signals(
            args.region,
            pois_path=args.pois,
            snapshot_path=args.snapshot,
            max_calls=args.max_calls,
            sleep_s=args.sleep_s,
            ttl_days=args.ttl_days,
            dry_run=args.dry_run,
            use_db=args.db,
            usage_path=args.usage_file,
        )
        if args.season and not args.dry_run:
            season_summary = populate_season_signals(
                args.region,
                pois_path=args.pois,
                snapshot_path=args.snapshot,
                ttl_days=args.ttl_days,
                use_db=args.db,
            )
            summary["season_written"] = season_summary["season_written"]
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    mode = "DRY RUN" if summary["dry_run"] else "FETCH"
    extra = f" season_written={summary['season_written']}" if "season_written" in summary else ""
    cap_info = summary.get("daily_cap") or {}
    cap_text = f" daily_used={cap_info.get('used', 0)}/{cap_info.get('limit', 0)}" if cap_info else ""
    print(
        f"[{mode}] region={summary['region']} total={summary['total_pois']} "
        f"with_google_place_id={summary['eligible_with_google_place_id']} "
        f"selected={summary['selected_for_fetch']} skipped={summary['skipped_no_google_place_id']} "
        f"written={summary['written']} errors={summary['errors']}{cap_text}{extra}"
    )
    for item in summary["plan"]:
        print(f"  would fetch: {item['poi_key']} ({item['name']}) -> {item['google_place_id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
