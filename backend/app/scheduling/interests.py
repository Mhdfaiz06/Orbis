"""Interest catalogue (spec 16 section 2.4): the one list the app (shared/interests.ts) and the scheduler share.

A place matches an interest when its category is one of the interest's categories, or when its name or description
contains one of the interest's keywords. Interests marked `estimated` are matched by keyword only (the data has no
tag for them yet), and the app says so. `tests/backend/test_interests_catalogue.py` checks that this file and
shared/interests.ts agree.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Interest:
    key: str
    label: str
    icon: str
    # recommender-vocabulary categories (fetch_engine/export.RECOMMENDER_CATEGORY values)
    categories: tuple[str, ...]
    # lower-case words found in the name or description
    keywords: tuple[str, ...]
    # True: matched by keyword only, so the app marks the match "estimated"
    estimated: bool = False
    # False: no data behind it yet, so the app does not offer it
    available: bool = True


CATALOGUE: tuple[Interest, ...] = (
    Interest("nature", "Nature", "leaf", ("nature",), ("forest", "hill", "lake", "park", "garden")),
    Interest("tea", "Tea & plantations", "cup", (), ("tea", "estate", "plantation"), estimated=True),
    Interest("viewpoints", "Viewpoints", "binoculars", ("viewpoint",), ("viewpoint", "view point", "peak", "top")),
    Interest("waterfalls", "Waterfalls", "drop", (), ("waterfall", "falls"), estimated=True),
    Interest("historic", "Historic & heritage", "columns", ("historical",), ("fort", "palace", "monument", "ruins")),
    Interest("devotional", "Devotional", "lamp", ("religious",), ("temple", "church", "mosque", "masjid", "shrine")),
    Interest("wildlife", "Wildlife", "paw", ("wildlife",), ("national park", "sanctuary", "safari", "wildlife")),
    Interest("adventure", "Adventure", "mountain", ("adventure",), ("trek", "rafting", "zipline", "boating")),
    Interest("beaches", "Beaches", "wave", (), ("beach",), estimated=True),
    Interest("backwaters", "Backwaters", "boat", (), ("backwater", "houseboat", "kayal", "canal"), estimated=True),
    Interest("museums", "Museums", "frame", ("museum",), ("museum", "gallery")),
    Interest("food_markets", "Food & markets", "basket", ("shopping",), ("market", "bazaar")),
    Interest("spices", "Spices", "pepper", (), ("spice", "cardamom", "pepper"), estimated=True),
    Interest("festivals", "Festivals & events", "star", (), ("festival",), estimated=True, available=False),
)

BY_KEY: dict[str, Interest] = {i.key: i for i in CATALOGUE}

# Old requests send recommender categories in `preferences.interests`; each becomes the interest that owns it.
CATEGORY_TO_INTEREST = {
    "nature": "nature", "viewpoint": "viewpoints", "historical": "historic", "religious": "devotional",
    "wildlife": "wildlife", "adventure": "adventure", "beach": "beaches", "museum": "museums",
    "shopping": "food_markets", "leisure": "nature",
}


def _text(poi: dict) -> str:
    return f"{poi.get('name', '')} {poi.get('description', '')}".lower()


def _has_word(text: str, word: str) -> bool:
    return re.search(rf"(?<![a-z]){re.escape(word)}", text) is not None


def matches(interest: Interest, poi: dict) -> bool:
    if poi.get("category") in interest.categories:
        return True
    text = _text(poi)
    return any(_has_word(text, w) for w in interest.keywords)


def matched_interests(poi: dict, keys) -> list[str]:
    return [k for k in keys if k in BY_KEY and matches(BY_KEY[k], poi)]


def recommender_interests(keys) -> list[str]:
    """Recommender categories behind the chosen interests (for the shortlist of the recommender)."""
    out: list[str] = []
    for k in keys:
        interest = BY_KEY.get(k)
        for c in interest.categories if interest else ():
            if c not in out:
                out.append(c)
    return out
