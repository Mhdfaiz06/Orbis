"""What we ask Google Places (New) for: named field groups, each with the SKU tier its fields bill at.

Verified 2026-12-11 against Google's SKU pages (docs/webapp/PHASE_G_REPORT.md, step 0): a request bills at the
highest tier of any field in its mask, so one Enterprise field makes the whole call Enterprise.

  G0 identity  place id (Text Search with places.id only: IDs Only, free); kept permanently
  G1 status    display name, business status, Google Maps link, location, address, types (Pro)
  G2 hours     regular opening hours; current hours only for today's stops (Enterprise)
  G3 quality   rating, rating count, price level (Enterprise)
  G4 contact   phone, website (Enterprise; display only)

Never requested: reviews, photos, and the atmosphere fields (editorial summary, reservable, dine-in, ...).
"""

from __future__ import annotations

from typing import Iterable

IDS_ONLY, ESSENTIALS, PRO, ENTERPRISE, ATMOSPHERE = "ids_only", "essentials", "pro", "enterprise", "atmosphere"
TIERS = (IDS_ONLY, ESSENTIALS, PRO, ENTERPRISE, ATMOSPHERE)
TIER_RANK = {t: i for i, t in enumerate(TIERS)}

# Place Details (New) field -> tier (only fields we might send, plus the forbidden ones so the check knows them).
FIELD_TIER = {
    "id": IDS_ONLY, "name": IDS_ONLY, "attributions": IDS_ONLY, "photos": IDS_ONLY,
    "location": ESSENTIALS, "formattedAddress": ESSENTIALS, "types": ESSENTIALS, "shortFormattedAddress": ESSENTIALS,
    "displayName": PRO, "primaryType": PRO, "businessStatus": PRO, "googleMapsUri": PRO,
    "regularOpeningHours": ENTERPRISE, "currentOpeningHours": ENTERPRISE, "nationalPhoneNumber": ENTERPRISE,
    "internationalPhoneNumber": ENTERPRISE, "websiteUri": ENTERPRISE, "rating": ENTERPRISE,
    "userRatingCount": ENTERPRISE, "priceLevel": ENTERPRISE,
    "reservable": ATMOSPHERE, "reviews": ATMOSPHERE, "editorialSummary": ATMOSPHERE, "servesBreakfast": ATMOSPHERE,
    "dineIn": ATMOSPHERE, "takeout": ATMOSPHERE, "goodForChildren": ATMOSPHERE, "allowsDogs": ATMOSPHERE,
    "outdoorSeating": ATMOSPHERE, "liveMusic": ATMOSPHERE, "accessibilityOptions": ATMOSPHERE,
}

# Reviews and photos need author credit and links we do not show; atmosphere fields are the dearest SKU.
FORBIDDEN = frozenset({"reviews", "photos"} | {f for f, t in FIELD_TIER.items() if t == ATMOSPHERE})

G1, G2, G3, G4 = "G1", "G2", "G3", "G4"
GROUPS: dict[str, tuple[str, ...]] = {
    G1: ("displayName", "businessStatus", "googleMapsUri", "location", "formattedAddress", "types", "primaryType"),
    G2: ("regularOpeningHours",),
    G3: ("rating", "userRatingCount", "priceLevel"),
    G4: ("nationalPhoneNumber", "internationalPhoneNumber", "websiteUri"),
}
GROUP_LABEL = {G1: "status", G2: "hours", G3: "quality", G4: "contact"}
CURRENT_HOURS = "currentOpeningHours"  # added to G2 only for today's stops

# Text Search: the id only keeps it in "Text Search Essentials (IDs Only)", which is free.
SEARCH_FIELDS = ("places.id",)

# Which payload keys each group fills (to know what a cached Google payload already holds).
GROUP_OF_FIELD = {f: g for g, fields in GROUPS.items() for f in fields}
GROUP_OF_FIELD[CURRENT_HOURS] = G2


def tier_of(fields: Iterable[str]) -> str:
    """The Place Details SKU of a mask: the highest tier among its fields (an unknown field counts as Atmosphere)."""
    best = IDS_ONLY
    for f in fields:
        t = FIELD_TIER.get(f, ATMOSPHERE)
        if TIER_RANK[t] > TIER_RANK[best]:
            best = t
    return best


def search_tier_of(fields: Iterable[str]) -> str:
    """The Text Search SKU of a mask: IDs Only for places.id/name/attributions; any other field is at least Pro."""
    best = IDS_ONLY
    for f in fields:
        bare = f.removeprefix("places.")
        t = IDS_ONLY if bare in ("id", "name", "attributions") else max(PRO, FIELD_TIER.get(bare, ATMOSPHERE), key=TIER_RANK.get)
        if TIER_RANK[t] > TIER_RANK[best]:
            best = t
    return best


def build_mask(groups: Iterable[str], current_hours: bool = False) -> tuple[tuple[str, ...], str]:
    """(fields, tier) for a Place Details request of these groups. Raises on a forbidden field (never sent)."""
    fields = ["id"]
    for g in sorted(set(groups)):
        for f in GROUPS[g]:
            if f not in fields:
                fields.append(f)
        if g == G2 and current_hours:
            fields.append(CURRENT_HOURS)
    bad = FORBIDDEN.intersection(fields)
    if bad:
        raise ValueError(f"forbidden Places fields: {sorted(bad)}")
    return tuple(fields), tier_of(fields)
