"""CLI for safely matching local POIs to Google Place IDs (M1-A).

Defaults to ``--dry-run`` (offline catalog preflight unless live matching is
explicitly requested with ``--live``). Never invents missing Google Place IDs
and never modifies ``data/<region>_pois.json`` unless ``--write`` is passed.

Usage:
    python scripts/match_google_places.py --region munnar --dry-run
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any, Callable, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fetch_engine.sources.google_match import (  # noqa: E402
    DEFAULT_AMBIGUITY_MARGIN,
    DEFAULT_MATCH_RADIUS_M,
    DEFAULT_MIN_SIMILARITY,
    match_pois_to_google,
    search_google_candidates,
)
from fetch_engine.sources.google_match import SEARCH_FIELD_MASK  # noqa: E402
from fetch_engine.sources.places_cap import make_places_daily_cap  # noqa: E402
from backend.app.places.fields import search_tier_of  # noqa: E402


def run_match_cli(
    *,
    region: str,
    pois_path: Optional[Path] = None,
    dry_run: bool = True,
    live: bool = False,
    max_queries: int = 25,
    max_distance_m: float = DEFAULT_MATCH_RADIUS_M,
    min_similarity: float = DEFAULT_MIN_SIMILARITY,
    ambiguity_margin: float = DEFAULT_AMBIGUITY_MARGIN,
    sleep_s: float = 0.2,
    search_fn: Any = None,
    daily_cap: Any = None,
    usage_store: Any = None,
    usage_path: Optional[Path] = None,
    daily_cap_limit: Optional[int] = None,
    use_db: bool = False,
    today: Callable[[], date] = date.today,
) -> tuple[list[dict[str, Any]], dict[str, Any], Path]:
    if max_queries < 0:
        raise ValueError("--max must be >= 0.")
    target = Path(pois_path) if pois_path is not None else REPO_ROOT / "data" / f"{region}_pois.json"
    if not target.exists():
        raise FileNotFoundError(f"POI file {target} not found.")
    raw = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"POI file {target} must contain a JSON array.")

    resolved_search = None if dry_run else search_fn
    if dry_run and search_fn is not None:
        resolved_search = search_fn
    if resolved_search is None and live and not dry_run:
        resolved_search = lambda poi: search_google_candidates(
            str(poi["name"]),
            float(poi["latitude"]),
            float(poi["longitude"]),
            radius_m=max_distance_m,
        )

    cap = daily_cap or make_places_daily_cap(
        tier=search_tier_of(SEARCH_FIELD_MASK.split(",")),  # Text Search Pro, in the shared Places ledger
        usage_store=usage_store,
        usage_path=usage_path,
        limit=daily_cap_limit,
        today=today,
        use_db=use_db,
    )

    updated, report = match_pois_to_google(
        raw,
        search_fn=resolved_search,
        max_distance_m=max_distance_m,
        min_similarity=min_similarity,
        ambiguity_margin=ambiguity_margin,
        max_queries=max_queries,
        sleep_s=sleep_s,
        dry_run=dry_run,
        daily_cap=cap,
    )
    if not dry_run:
        target.write_text(json.dumps(updated, indent=2, ensure_ascii=False), encoding="utf-8")
    return updated, report, target


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Safe Google Place ID matching CLI (M1-A)")
    parser.add_argument("--region", default="munnar")
    parser.add_argument("--pois", type=Path, default=None, help="optional POI JSON path")
    parser.add_argument("--dry-run", action="store_true", default=True, help="report matches without writing files (default)")
    parser.add_argument("--write", action="store_true", help="persist accepted google_place_id matches (requires --live)")
    parser.add_argument("--live", action="store_true", help="call live Google Places Text Search using GOOGLE_PLACES_API_KEY")
    parser.add_argument("--max", dest="max_queries", type=int, default=25, help="max Google Text Search queries per run")
    parser.add_argument("--max-distance-m", type=float, default=DEFAULT_MATCH_RADIUS_M)
    parser.add_argument("--min-similarity", type=float, default=DEFAULT_MIN_SIMILARITY)
    parser.add_argument("--sleep", dest="sleep_s", type=float, default=0.2)
    parser.add_argument("--usage-file", type=Path, default=None, help="optional shared daily usage JSON path")
    parser.add_argument("--db", action="store_true", help="share daily usage table in Postgres when DATABASE_URL is configured")
    args = parser.parse_args(argv)

    dry_run = not args.write
    if not dry_run and not args.live:
        print("error: --write requires --live so unresolved POIs are never invented.", file=sys.stderr)
        return 1

    try:
        _, report, target = run_match_cli(
            region=args.region,
            pois_path=args.pois,
            dry_run=dry_run,
            live=args.live,
            max_queries=args.max_queries,
            max_distance_m=args.max_distance_m,
            min_similarity=args.min_similarity,
            sleep_s=args.sleep_s,
            usage_path=args.usage_file,
            use_db=args.db,
        )
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    mode = "DRY RUN" if report["dry_run"] else "WRITE"
    cap_info = report.get("daily_cap") or {}
    cap_text = f" daily_used={cap_info.get('used', 0)}/{cap_info.get('limit', 0)}" if cap_info else ""
    print(
        f"[{mode}] file={target.name} total={report['total_pois']} "
        f"queries_run={report['queries_run']} proposed={len(report['proposed'])} "
        f"rejected={len(report['rejected'])} skipped_generic={len(report['skipped_generic'])} "
        f"ambiguous={len(report['ambiguous'])} duplicate_claims={len(report['duplicate_claims'])} "
        f"pending_queries={len(report['pending_queries'])} unresolved={report['unresolved_count']}{cap_text}"
    )
    if report["skipped_generic"]:
        print("Sample skipped_generic:", [f"{x['ref']}:{x['name']}" for x in report["skipped_generic"][:8]])
    if report["ambiguous"]:
        print("Sample ambiguous:", [f"{x['ref']}:{x['name']} ({x['reason']})" for x in report["ambiguous"][:8]])
    if report["proposed"]:
        print("Proposed:", [(x["ref"], x["name"], x["google_place_id"], x["distance_m"], x["similarity"]) for x in report["proposed"][:8]])
    if report["rejected"]:
        print("Rejected:", [(x["ref"], x["name"], x["reason"]) for x in report["rejected"][:8]])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
