"""Seed cached JSON signals and monthly season rows into PostgreSQL safely (M1).

Usage:
    python scripts/seed_signals_db.py --dry-run
    python scripts/seed_signals_db.py
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.signals import DEFAULT_SNAPSHOT_PATH, PgSignalStore, seed_snapshot_to_pg  # noqa: E402


def main(argv: Optional[list[str]] = None) -> int:
    load_dotenv(REPO_ROOT / ".env", override=False)

    parser = argparse.ArgumentParser(description="Seed data/signals_snapshot.json into PostgreSQL orbis_place_signals/orbis_place_season.")
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT_PATH, help="path to signals_snapshot.json")
    parser.add_argument("--dry-run", action="store_true", help="inspect counts without writing to PostgreSQL")
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="overwrite existing DB records even if they are newer or already present",
    )
    args = parser.parse_args(argv)

    dsn = (os.getenv("DATABASE_URL") or "").strip()
    if not dsn:
        print("error: DATABASE_URL is not set in environment or .env.", file=sys.stderr)
        return 1
    if not args.snapshot.exists():
        print(f"error: Snapshot file {args.snapshot} not found.", file=sys.stderr)
        return 1

    try:
        pg_store = PgSignalStore(dsn)
        summary = seed_snapshot_to_pg(
            pg_store,
            snapshot_path=args.snapshot,
            preserve_existing=not args.overwrite,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    mode = "DRY RUN" if summary["dry_run"] else "SEED"
    missing = summary.get("missing_tables") or []
    missing_text = f" missing_tables={','.join(missing)}" if missing else ""
    print(
        f"[{mode}] entries={summary['total_snapshot_entries']} "
        f"signals(inserted={summary['signals_inserted']}, updated={summary['signals_updated']}, preserved={summary['signals_preserved']}) "
        f"season(inserted={summary['season_inserted']}, updated={summary['season_updated']}, preserved={summary['season_preserved']}) "
        f"duplicates={summary.get('duplicates_or_conflicts', 0)} validation_errors={len(summary.get('validation_errors') or [])}"
        f"{missing_text}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
