"""20 realistic plain-language sample sentences for M2 parser quality."""

from datetime import date

from recommender.nl_preferences import parse_preferences

TODAY = date(2026, 11, 23)  # Monday

SAMPLES: list[tuple[str, dict]] = [
    # 1. Normal English
    (
        "3 days in Munnar from 19 Dec with 4 friends, love waterfalls and viewpoints, budget 15000",
        {
            "destination": "Munnar",
            "start_date": "2026-12-19",
            "number_of_days": 3,
            "group_size": 4,
            "budget": 15000,
            "preferred_categories": ["nature", "viewpoint"],
        },
    ),
    # 2. Normal English with accessibility & car
    (
        "2-day family of 5 trip to Munnar by car, taking grandparents so need wheelchair access, history and tea",
        {
            "destination": "Munnar",
            "number_of_days": 2,
            "group_size": 5,
            "travel_mode": "driving",
            "accessibility_required": True,
            "interests": ["history", "tea"],
        },
    ),
    # 3. Abbreviation 3N/4D + this Saturday + couple + 10k
    (
        "Planning a 3N/4D Munnar trip this Saturday for a couple, budget around 10k, wildlife and photography",
        {
            "destination": "Munnar",
            "number_of_days": 4,
            "start_date": "2026-11-28",
            "group_size": 2,
            "budget": 10000,
            "preferred_categories": ["wildlife", "viewpoint"],
        },
    ),
    # 4. Common spelling mistakes
    (
        "2 days in munar with 3 friends, watrfall and musium, low budget",
        {
            "destination": "Munnar",
            "number_of_days": 2,
            "group_size": 3,
            "preferred_categories": ["nature", "museum"],
            "budget": 3000,
        },
    ),
    # 5. Informal English
    (
        "quick weekend getaway to Varkala, just chill on the beach and shopping, cheap",
        {
            "destination": "Varkala",
            "number_of_days": 2,
            "preferred_categories": ["beach", "shopping", "leisure"],
            "budget": 3000,
        },
    ),
    # 6. Solo + walking + tomorrow + Rs
    (
        "Solo 1 day walking tour in Kochi tomorrow, heritage and museum, under Rs 2500",
        {
            "destination": "Kochi",
            "group_size": 1,
            "number_of_days": 1,
            "travel_mode": "walking",
            "start_date": "2026-11-24",
            "preferred_categories": ["historical", "museum"],
            "budget": 2500,
        },
    ),
    # 7. Hinglish 1
    (
        "hum 4 log Munnar jaa rahe hain 3 din ke liye, chai aur jharna dekhna hai, budget around 12000",
        {
            "destination": "Munnar",
            "group_size": 4,
            "number_of_days": 3,
            "interests": ["tea", "nature"],
            "budget": 12000,
        },
    ),
    # 8. Hinglish 2
    (
        "couple trip to Wayanad this Friday, jungle safari aur mandir jaana hai, driving by car",
        {
            "destination": "Wayanad",
            "group_size": 2,
            "start_date": "2026-11-27",
            "preferred_categories": ["wildlife", "religious"],
            "travel_mode": "driving",
        },
    ),
    # 9. Hinglish 3
    (
        "akele jaana hai Alleppey 2 din ke liye, aaram aur beach, medium budget",
        {
            "destination": "Alleppey",
            "group_size": 1,
            "number_of_days": 2,
            "preferred_categories": ["leisure", "beach"],
            "budget": 6000,
        },
    ),
    # 10. Malayalam in Latin letters 1
    (
        "nammal 4 peru Munnar pokunnu 3 divasam, chaya thottam vellachattam kaananam, budget 8000",
        {
            "destination": "Munnar",
            "group_size": 4,
            "number_of_days": 3,
            "interests": ["tea", "nature"],
            "budget": 8000,
        },
    ),
    # 11. Malayalam in Latin letters 2
    (
        "nale Thekkady pokam 2 days, kaadu wildlife safari, family of 3, bus yatra",
        {
            "destination": "Thekkady",
            "start_date": "2026-11-24",
            "number_of_days": 2,
            "preferred_categories": ["wildlife"],
            "group_size": 3,
            "travel_mode": "transit",
        },
    ),
    # 12. Malayalam in Latin letters 3
    (
        "ambalam and palli kaananam Kochi 1 day, old parents koode undu, cab",
        {
            "destination": "Kochi",
            "number_of_days": 1,
            "preferred_categories": ["religious"],
            "accessibility_required": True,
            "travel_mode": "driving",
        },
    ),
    # 13. Cycling + viewpoints
    (
        "Cycling trip in Munnar for two days with 6 friends, sunrise views and hills",
        {
            "travel_mode": "cycling",
            "destination": "Munnar",
            "number_of_days": 2,
            "group_size": 6,
            "preferred_categories": ["viewpoint", "nature"],
        },
    ),
    # 14. 4D/3N + transit + currency symbol
    (
        "4D/3N Wayanad by train and bus, 5 persons, trekking and forest, upto ₹18,000",
        {
            "destination": "Wayanad",
            "number_of_days": 4,
            "travel_mode": "transit",
            "group_size": 5,
            "preferred_categories": ["adventure", "nature"],
            "budget": 18000,
        },
    ),
    # 15. Spelling mistakes 2
    (
        "3 days Munnar treking, wildilfe and hertiage places, luxury budget",
        {
            "number_of_days": 3,
            "destination": "Munnar",
            "preferred_categories": ["adventure", "wildlife", "historical"],
            "budget": 12000,
        },
    ),
    # 16. Ordinal date + wife + Rs.
    (
        "heading to Alleppey on 5th Jan for 2 days, just me and my wife, relax and spices shopping, Rs. 7500",
        {
            "destination": "Alleppey",
            "start_date": "2027-01-05",
            "number_of_days": 2,
            "group_size": 2,
            "preferred_categories": ["leisure", "shopping"],
            "budget": 7500,
        },
    ),
    # 17. Informal weekend + partner
    (
        "me and my partner want a quiet weekend in Munnar, tea and garden walks",
        {
            "group_size": 2,
            "number_of_days": 2,
            "destination": "Munnar",
            "interests": ["tea", "nature"],
            "travel_mode": "walking",
        },
    ),
    # 18. Hinglish + this Saturday + elderly
    (
        "this Saturday 3 days Munnar trip for 6 people with elderly parents, pahad views aur mandir, budget of 25000",
        {
            "start_date": "2026-11-28",
            "number_of_days": 3,
            "destination": "Munnar",
            "group_size": 6,
            "accessibility_required": True,
            "preferred_categories": ["viewpoint", "religious"],
            "budget": 25000,
        },
    ),
    # 19. Complex informal English
    (
        "Looking for a peaceful 4-day trip to Munnar with 4 friends, boating on a lake and easy trail, max 9k",
        {
            "destination": "Munnar",
            "number_of_days": 4,
            "group_size": 4,
            "preferred_categories": ["leisure", "nature"],
            "budget": 9000,
        },
    ),
    # 20. Mixed Malayalam/English + 2N/3D
    (
        "Munnar 2N/3D trip next Monday, 4 aalkar, charithram and shoping, mid budget",
        {
            "destination": "Munnar",
            "number_of_days": 3,
            "start_date": "2026-11-30",
            "group_size": 4,
            "preferred_categories": ["historical", "shopping"],
            "budget": 6000,
        },
    ),
]


def _sample_passes(sentence: str, expected: dict) -> tuple[bool, list[str]]:
    prefs = parse_preferences(sentence, TODAY).preferences
    failures: list[str] = []
    for key, expected_val in expected.items():
        actual_val = prefs.get(key)
        if isinstance(expected_val, list):
            actual_set = set(actual_val or [])
            missing = [item for item in expected_val if item not in actual_set]
            if missing:
                failures.append(f"{key}: missing {missing} in {actual_val!r}")
        elif actual_val != expected_val:
            failures.append(f"{key}: expected {expected_val!r}, got {actual_val!r}")
    return not failures, failures


def test_at_least_17_of_20_samples_pass():
    assert len(SAMPLES) == 20
    results = [(sentence, *_sample_passes(sentence, expected)) for sentence, expected in SAMPLES]
    passed = sum(1 for _, ok, _ in results if ok)
    failed_details = [
        f"- {sentence} -> {failures}"
        for sentence, ok, failures in results
        if not ok
    ]
    assert passed >= 17, (
        f"Only {passed}/20 sample sentences passed (need >= 17):\n" + "\n".join(failed_details)
    )
