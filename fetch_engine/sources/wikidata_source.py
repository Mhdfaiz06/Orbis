"""Wikidata (SPARQL) data source integration."""
from __future__ import annotations

import logging
import re
from typing import Any

from .. import config
from ..http import request_json
from ..models import RawPOI

log = logging.getLogger(__name__)

# Wikidata classes of interest (instance-of / subclass-of). Verify against
# https://www.wikidata.org if results look odd.
TYPE_QIDS = (
    "Q570116",  # tourist attraction
    "Q4989906",  # monument
    "Q34038",  # waterfall
    "Q8502",  # mountain
    "Q40080",  # beach
    "Q46169",  # national park
    "Q33506",  # museum
    "Q44539",  # temple
    "Q16970",  # church building
    "Q32815",  # mosque
    "Q57821",  # fortification
    "Q23397",  # lake
    "Q12323",  # dam
)

_WKT_POINT = re.compile(r"Point\(\s*(-?[\d.]+)\s+(-?[\d.]+)\s*\)")


def build_query(region: config.Region) -> str:
    values = " ".join(f"wd:{q}" for q in TYPE_QIDS)
    return f"""SELECT ?item ?itemLabel ?itemDescription ?coord ?typeLabel WHERE {{
  SERVICE wikibase:box {{
    ?item wdt:P625 ?coord .
    bd:serviceParam wikibase:cornerSouthWest "Point({region.west} {region.south})"^^geo:wktLiteral .
    bd:serviceParam wikibase:cornerNorthEast "Point({region.east} {region.north})"^^geo:wktLiteral .
  }}
  VALUES ?type {{ {values} }}
  ?item wdt:P31/wdt:P279* ?type .
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
}}"""


def parse_bindings(payload: dict[str, Any]) -> list[RawPOI]:
    by_qid: dict[str, RawPOI] = {}
    for row in payload.get("results", {}).get("bindings", []):
        qid = row["item"]["value"].rsplit("/", 1)[-1]
        label = row.get("itemLabel", {}).get("value", "")
        match = _WKT_POINT.match(row.get("coord", {}).get("value", ""))
        if not match or not label or re.fullmatch(r"Q\d+", label):
            continue  # unlabeled or no coordinates
        type_label = row.get("typeLabel", {}).get("value", "")
        if qid in by_qid:
            if type_label and type_label not in by_qid[qid].hints:
                by_qid[qid].hints.append(type_label)
            continue
        lon, lat = float(match.group(1)), float(match.group(2))
        by_qid[qid] = RawPOI(
            source="wikidata",
            source_id=qid,
            wikidata_id=qid,
            name=label,
            latitude=lat,
            longitude=lon,
            description=row.get("itemDescription", {}).get("value"),
            hints=[type_label] if type_label else [],
        )
    return list(by_qid.values())


def load_file(path) -> list[RawPOI]:
    """Load a saved SPARQL JSON result (query.wikidata.org -> Download -> JSON)."""
    import json
    from pathlib import Path

    from ..http import FetchError

    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise FetchError(f"Cannot read Wikidata JSON file {path}: {exc}") from exc
    if "results" not in payload:
        raise FetchError(f"{path} is not a SPARQL JSON result (no 'results' key)")
    return parse_bindings(payload)


def fetch(
    region: config.Region, *, offline: bool = False, refresh: bool = False
) -> list[RawPOI]:
    query = build_query(region)
    payload = request_json(
        "GET",
        config.WIKIDATA_URL,
        namespace="wikidata",
        cache_key=query,
        offline=offline,
        refresh=refresh,
        params={"query": query, "format": "json"},
    )
    pois = parse_bindings(payload)
    log.info("Wikidata: %d POIs in %s", len(pois), region.name)
    return pois
