"""Fetch pipeline orchestration and CLI.

Examples:
    python -m fetch_engine.pipeline --region munnar --out data/munnar_pois.json
    python -m fetch_engine.pipeline --region munnar --offline      # use cache only
    python -m fetch_engine.pipeline --region munnar --llm --db     # Gemini + Postgres
"""
from __future__ import annotations

import argparse
import logging
import sys
from collections import Counter
from pathlib import Path
from typing import Optional

from . import config, dedup, export, filters
from .enrichment import llm_categorize
from .http import FetchError
from .models import POI, RawPOI
from .sources import google_source, osm_source, wikidata_source

log = logging.getLogger("fetch_engine")


def run(
    region: config.Region,
    *,
    use_google: bool = False,
    use_llm: bool = False,
    offline: bool = False,
    refresh: bool = False,
    osm_json: Optional[Path] = None,
    wikidata_json: Optional[Path] = None,
    raws: Optional[list[RawPOI]] = None,
) -> list[POI]:
    """Fetch -> conflate -> name filter -> categorise. ``raws`` lets tests inject source data.

    ``osm_json`` / ``wikidata_json`` load a manually exported file instead of
    calling the live service (fallback when a public server is down).
    """
    if raws is None:
        raws = []
        fetchers = [
            ("osm", (lambda: osm_source.load_file(osm_json)) if osm_json
             else (lambda: osm_source.fetch(region, offline=offline, refresh=refresh))),
            ("wikidata", (lambda: wikidata_source.load_file(wikidata_json)) if wikidata_json
             else (lambda: wikidata_source.fetch(region, offline=offline, refresh=refresh))),
        ]
        if use_google:
            fetchers.append(
                ("google", lambda: google_source.fetch(region, offline=offline, refresh=refresh))
            )
        for name, fetch in fetchers:
            try:
                raws.extend(fetch())
            except FetchError as exc:
                if name == "osm":  # OSM is the backbone; others degrade gracefully
                    raise
                log.error("Source %s failed and was SKIPPED: %s", name, exc)
    pois = dedup.deduplicate(raws)
    log.info("Conflated %d raw records into %d POIs", len(raws), len(pois))
    pois = filters.drop_non_tourist(pois)
    return llm_categorize.categorize(pois, use_llm=use_llm)


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="fetch_engine", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--region", default="munnar", help=f"one of {sorted(config.REGIONS)}")
    ap.add_argument("--bbox", help="custom 'south,west,north,east' (overrides preset)")
    ap.add_argument("--google", action="store_true", help="backfill from Google Places")
    ap.add_argument("--llm", action="store_true", help="Gemini fallback categorisation")
    ap.add_argument("--offline", action="store_true", help="use cached responses only")
    ap.add_argument("--refresh", action="store_true", help="ignore cache and re-fetch live")
    ap.add_argument("--osm-json", type=Path, help="use an Overpass JSON export instead of fetching")
    ap.add_argument("--wikidata-json", type=Path, help="use a SPARQL JSON export instead of fetching")
    ap.add_argument("--print-query", choices=["osm", "wikidata"],
                    help="print the query for the region (paste into overpass-turbo.eu / query.wikidata.org), then exit")
    ap.add_argument("--db", action="store_true", help="upsert into Postgres (DATABASE_URL)")
    ap.add_argument("--apply-schema", action="store_true", help="create tables, then exit")
    ap.add_argument("--out", type=Path, help="recommender-format JSON output path")
    ap.add_argument("--full-out", type=Path, help="full-detail JSON output path")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(name)s: %(message)s")

    try:
        if args.apply_schema:
            from . import db
            db.apply_schema()
            print("Schema applied.")
            return 0
        if args.bbox:
            region = config.region_from_bbox(args.region, args.bbox)
        elif args.region in config.REGIONS:
            region = config.REGIONS[args.region]
        else:
            ap.error(f"unknown region {args.region!r}; use --bbox or one of {sorted(config.REGIONS)}")
        if args.print_query:
            query = (osm_source if args.print_query == "osm" else wikidata_source).build_query(region)
            print(query)
            return 0
        pois = run(region, use_google=args.google, use_llm=args.llm, offline=args.offline,
                   refresh=args.refresh, osm_json=args.osm_json, wikidata_json=args.wikidata_json)
    except (config.ConfigError, FetchError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    counts = Counter(p.category or "UNCATEGORISED" for p in pois)
    print(f"{len(pois)} POIs in {region.name}:")
    for cat, n in counts.most_common():
        print(f"  {cat:20s} {n}")
    if counts.get("UNCATEGORISED"):
        print("  (uncategorised POIs are excluded from the recommender export; use --llm)")

    out = args.out or Path("data") / f"{region.name}_pois.json"
    export.write_json(export.to_recommender_json(pois, region.name), out)
    print(f"Recommender JSON -> {out}")
    if args.full_out:
        export.write_json(export.to_full_json(pois), args.full_out)
        print(f"Full JSON -> {args.full_out}")
    if args.db:
        from . import db
        n = db.upsert_pois([p for p in pois if p.category], region.name)
        print(f"Upserted {n} POIs into Postgres")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
