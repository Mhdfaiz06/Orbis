"""Kerala's 14 districts (spec 16 section 4.3) and the older preset areas that sit inside them.

Places are fetched per district inside the district's OSM administrative boundary (admin_level 5) used as an
Overpass area, so each place belongs to exactly one district. The preset areas (munnar, thekkady, ...) stay as their
own regions so old ids and trips still resolve; `AREAS` says which district holds each.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class District:
    key: str
    label: str
    # spellings OSM uses for the boundary's name or name:en
    osm_names: tuple[str, ...]


DISTRICTS: tuple[District, ...] = (
    District("thiruvananthapuram", "Thiruvananthapuram", ("Thiruvananthapuram", "Thiruvananthapuram district", "Trivandrum")),
    District("kollam", "Kollam", ("Kollam", "Kollam district")),
    District("pathanamthitta", "Pathanamthitta", ("Pathanamthitta", "Pathanamthitta district")),
    District("alappuzha", "Alappuzha", ("Alappuzha", "Alappuzha district", "Alleppey")),
    District("kottayam", "Kottayam", ("Kottayam", "Kottayam district")),
    District("idukki", "Idukki", ("Idukki", "Idukki district")),
    District("ernakulam", "Ernakulam", ("Ernakulam", "Ernakulam district")),
    District("thrissur", "Thrissur", ("Thrissur", "Thrissur district", "Trichur")),
    District("palakkad", "Palakkad", ("Palakkad", "Palakkad district", "Palghat")),
    District("malappuram", "Malappuram", ("Malappuram", "Malappuram district")),
    District("kozhikode", "Kozhikode", ("Kozhikode", "Kozhikode district", "Calicut")),
    District("wayanad", "Wayanad", ("Wayanad", "Wayanad district")),
    District("kannur", "Kannur", ("Kannur", "Kannur district", "Cannanore")),
    District("kasaragod", "Kasaragod", ("Kasaragod", "Kasaragod district", "Kasargod")),
)

BY_KEY = {d.key: d for d in DISTRICTS}

# preset area -> the district it lies in (wayanad is the district itself)
AREAS = {
    "munnar": "idukki",
    "thekkady": "idukki",
    "alleppey": "alappuzha",
    "kochi": "ernakulam",
    "varkala": "thiruvananthapuram",
}

AREA_LABELS = {"munnar": "Munnar", "thekkady": "Thekkady", "alleppey": "Alleppey", "kochi": "Kochi",
               "varkala": "Varkala"}

# the order of the data runs (spec 18 section 2)
RUN_ORDER = ("thiruvananthapuram", "kottayam", "thrissur", "kozhikode", "kannur", "palakkad", "pathanamthitta",
             "kollam", "malappuram", "kasaragod", "ernakulam", "alappuzha", "idukki", "wayanad")

# "ready" when it has at least this many named places with coordinates in at least this many categories
READY_MIN_PLACES = 40
READY_MIN_CATEGORIES = 3


def data_status(place_count: int, category_count: int) -> str:
    if place_count >= READY_MIN_PLACES and category_count >= READY_MIN_CATEGORIES:
        return "ready"
    return "limited" if place_count > 0 else "none"


def match_boundary(names: dict[str, str]) -> str | None:
    """The district key whose OSM spellings match a boundary's tags (name, name:en), or None."""
    values = {v.strip().lower() for k, v in names.items() if k in ("name", "name:en") and v}
    for d in DISTRICTS:
        if values & {n.lower() for n in d.osm_names}:
            return d.key
    return None
