"""Mocked unit tests for safe Google Place ID matching (M1-A)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fetch_engine.config import ConfigError
from fetch_engine.sources.google_match import (
    SEARCH_FIELD_MASK,
    evaluate_candidate_matches,
    find_local_ambiguities,
    is_generic_name,
    match_pois_to_google,
    search_google_candidates,
)
from scripts.match_google_places import main as match_cli_main


def _poi(poi_id: str, name: str, lat: float = 10.0889, lon: float = 77.0595, **extra):
    row = {
        "poi_id": poi_id,
        "name": name,
        "category": "nature",
        "latitude": lat,
        "longitude": lon,
    }
    row.update(extra)
    return row


def test_search_google_candidates_requests_minimal_mask_and_requires_key(monkeypatch):
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    with pytest.raises(ConfigError):
        search_google_candidates("Tea Museum", 10.0889, 77.0595)

    captured = []

    def fake_post(url, headers, body):
        captured.append((url, headers, body))
        return {
            "places": [
                {
                    "id": "ChIJ_tea",
                    "displayName": {"text": "KDHP Tea Museum"},
                    "location": {"latitude": 10.0890, "longitude": 77.0596},
                }
            ]
        }

    places = search_google_candidates("KDHP Tea Museum", 10.0889, 77.0595, api_key="k", http_post=fake_post)
    assert len(places) == 1
    assert captured[0][0].endswith(":searchText")
    assert captured[0][1]["X-Goog-FieldMask"] == SEARCH_FIELD_MASK
    assert captured[0][2]["locationBias"]["circle"]["radius"] == 300.0


def test_successful_match_and_rejected_distance_or_similarity():
    tea = _poi("munnar_052", "KDHP Tea Museum", 10.0889, 77.0595)
    good = evaluate_candidate_matches(
        tea,
        [
            {"id": "ChIJ_far", "displayName": {"text": "KDHP Tea Museum"}, "location": {"latitude": 10.20, "longitude": 77.20}},
            {"id": "ChIJ_wrong", "displayName": {"text": "Spice Shop"}, "location": {"latitude": 10.0890, "longitude": 77.0596}},
            {"id": "ChIJ_tea_ok", "displayName": {"text": "KDHP Tea Museum Munnar"}, "location": {"latitude": 10.0890, "longitude": 77.0596}},
        ],
    )
    assert good["status"] == "proposed"
    assert good["google_place_id"] == "ChIJ_tea_ok"
    assert good["distance_m"] < 50.0
    assert good["similarity"] >= 0.45

    too_far = evaluate_candidate_matches(
        tea,
        [{"id": "ChIJ_far", "displayName": {"text": "KDHP Tea Museum"}, "location": {"latitude": 10.12, "longitude": 77.09}}],
    )
    assert too_far["status"] == "rejected"
    assert "distance_exceeded" in too_far["reason"]

    wrong_name = evaluate_candidate_matches(
        tea,
        [{"id": "ChIJ_wrong", "displayName": {"text": "Munnar Spice Bakery"}, "location": {"latitude": 10.0890, "longitude": 77.0596}}],
    )
    assert wrong_name["status"] == "rejected"
    assert "low_name_similarity" in wrong_name["reason"]


def test_generic_names_are_skipped_without_calling_search():
    for generic in ("", "Temple", "siva temple", "Jeep Safari", "Photo Point", "Park Area", "Mosque"):
        assert is_generic_name(generic) is True
    assert is_generic_name("Eravikulam National Park") is False
    assert is_generic_name("KDHP Tea Museum") is False

    called = []
    pois = [
        _poi("munnar_156", "Temple", 10.077, 77.058),
        _poi("munnar_043", "Jeep Safari", 10.020, 77.034),
        _poi("munnar_030", "Eravikulam National Park", 10.1912, 77.0587),
    ]

    def fake_search(poi):
        called.append(poi["poi_id"])
        return [{"id": "ChIJ_eravikulam", "displayName": {"text": "Eravikulam National Park"}, "location": {"latitude": 10.1913, "longitude": 77.0588}}]

    updated, report = match_pois_to_google(pois, search_fn=fake_search, dry_run=False)
    assert called == ["munnar_030"]
    assert len(report["skipped_generic"]) == 2
    assert len(report["proposed"]) == 1
    by_id = {p["poi_id"]: p for p in updated}
    assert by_id["munnar_030"]["google_place_id"] == "ChIJ_eravikulam"
    # Generic / unresolved POIs must never get an invented ID.
    assert "google_place_id" not in by_id["munnar_156"]
    assert "google_place_id" not in by_id["munnar_043"]


def test_ambiguous_google_candidates_and_local_ambiguities_never_guess():
    # Case 1: Local catalog ambiguity (near-duplicate names within 150m & duplicate names)
    local_ambig = find_local_ambiguities([
        _poi("munnar_026", "Devi Malai", 10.0500, 77.1200),
        _poi("munnar_027", "Devimala", 10.0504, 77.1201),
        _poi("munnar_022", "CSI Church", 10.0738, 77.1463),
        _poi("munnar_023", "CSI church", 10.0820, 77.0616),
    ])
    assert {"munnar_026", "munnar_027", "munnar_022", "munnar_023"} <= set(local_ambig)

    # Case 2: Two Google candidates with near-identical scores -> rejected as ambiguous.
    poi = _poi("munnar_060", "Attukad Waterfalls", 10.025, 77.015)
    updated, report = match_pois_to_google(
        [poi],
        search_fn=lambda _p: [
            {"id": "ChIJ_attukad_1", "displayName": {"text": "Attukad Waterfalls"}, "location": {"latitude": 10.0251, "longitude": 77.0151}},
            {"id": "ChIJ_attukad_2", "displayName": {"text": "Attukad Waterfalls View"}, "location": {"latitude": 10.0253, "longitude": 77.0152}},
        ],
        ambiguity_margin=0.25,
        dry_run=False,
    )
    assert report["proposed"] == []
    assert len(report["ambiguous"]) == 1
    assert report["ambiguous"][0]["status"] == "ambiguous"
    assert "google_place_id" not in updated[0]


def test_duplicate_google_place_id_claims_are_detected_and_blocked():
    pois = [
        _poi("munnar_101", "Blossom Hydel Park", 10.080, 77.060),
        _poi("munnar_102", "Blossom Garden", 10.082, 77.062),  # >150m apart so queried individually
        _poi("munnar_103", "Rose Garden", 10.085, 77.070, google_place_id="ChIJ_rose_existing"),
        _poi("munnar_104", "Munnar Rose Park", 10.087, 77.072),
    ]

    responses = {
        "munnar_101": [{"id": "ChIJ_blossom_dup", "displayName": {"text": "Blossom Hydel Park"}, "location": {"latitude": 10.0801, "longitude": 77.0601}}],
        "munnar_102": [{"id": "ChIJ_blossom_dup", "displayName": {"text": "Blossom Garden Park"}, "location": {"latitude": 10.0821, "longitude": 77.0621}}],
        "munnar_104": [{"id": "ChIJ_rose_existing", "displayName": {"text": "Munnar Rose Garden Park"}, "location": {"latitude": 10.0871, "longitude": 77.0721}}],
    }

    updated, report = match_pois_to_google(
        pois,
        search_fn=lambda p: responses[p["poi_id"]],
        min_similarity=0.35,
        dry_run=False,
    )
    assert report["proposed"] == []
    assert "ChIJ_blossom_dup" in report["duplicate_claims"]
    assert "ChIJ_rose_existing" in report["duplicate_claims"]
    by_id = {p["poi_id"]: p for p in updated}
    assert "google_place_id" not in by_id["munnar_101"]
    assert "google_place_id" not in by_id["munnar_102"]
    assert "google_place_id" not in by_id["munnar_104"]
    assert by_id["munnar_103"]["google_place_id"] == "ChIJ_rose_existing"


def test_dry_run_never_modifies_file_and_offline_cli_blocks_network(tmp_path, monkeypatch, capsys):
    import httpx

    def boom(*args, **kwargs):
        raise AssertionError("Offline --dry-run must never touch Google Places")

    monkeypatch.setattr(httpx, "post", boom)

    pois = [
        _poi("munnar_001", "Temple", 10.077, 77.058),
        _poi("munnar_002", "KDHP Tea Museum", 10.0889, 77.0595),
        _poi("munnar_003", "Devi Malai", 10.0500, 77.1200),
        _poi("munnar_004", "Devimala", 10.0504, 77.1201),
    ]
    pois_file = tmp_path / "munnar_pois.json"
    original_text = json.dumps(pois, indent=2)
    pois_file.write_text(original_text, encoding="utf-8")

    # Mocked dry-run reports proposed/rejected/skipped/ambiguous without changing records.
    updated_mem, report = match_pois_to_google(
        pois,
        search_fn=lambda p: [{"id": "ChIJ_tea", "displayName": {"text": "KDHP Tea Museum"}, "location": {"latitude": 10.0889, "longitude": 77.0595}}],
        dry_run=True,
    )
    assert len(report["proposed"]) == 1
    assert len(report["skipped_generic"]) == 1
    assert len(report["ambiguous"]) == 2
    assert "google_place_id" not in updated_mem[1]  # dry_run leaves records clean

    # Offline CLI --dry-run preserves file byte-for-byte.
    rc = match_cli_main(["--region", "munnar", "--pois", str(pois_file), "--dry-run"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "[DRY RUN]" in out
    assert "skipped_generic=1" in out
    assert "ambiguous=2" in out
    assert "pending_queries=1" in out
    assert pois_file.read_text(encoding="utf-8") == original_text


def test_matching_respects_daily_cap_across_runs_and_dry_run_never_consumes_quota(tmp_path, monkeypatch):
    import httpx
    from scripts.match_google_places import run_match_cli

    def boom(*args, **kwargs):
        raise AssertionError("Dry-run --live must never touch Google Places")

    monkeypatch.setattr(httpx, "post", boom)
    monkeypatch.setenv("PLACES_DAILY_CAP", "3")
    usage_file = tmp_path / "shared_usage.json"
    monkeypatch.setenv("PLACES_USAGE_FILE", str(usage_file))

    pois = [
        _poi("munnar_001", "Eravikulam National Park", 10.1912, 77.0587),
        _poi("munnar_002", "KDHP Tea Museum", 10.0889, 77.0595),
        _poi("munnar_003", "Mattupetty Dam", 10.1065, 77.1243),
        _poi("munnar_004", "Echo Point Munnar", 10.1200, 77.1900),
    ]
    pois_file = tmp_path / "munnar_pois.json"
    pois_file.write_text(json.dumps(pois, indent=2), encoding="utf-8")

    # Dry-run even with live=True makes zero HTTP calls and creates/consumes zero quota.
    _, dry_report, _ = run_match_cli(region="munnar", pois_path=pois_file, dry_run=True, live=True)
    assert dry_report["queries_run"] == 0
    assert dry_report["daily_cap"]["used"] == 0
    assert not usage_file.exists()

    def fake_search(poi):
        return [{
            "id": f"ChIJ_{poi['poi_id']}",
            "displayName": {"text": poi["name"]},
            "location": {"latitude": poi["latitude"], "longitude": poi["longitude"]},
        }]

    # Run 1: --max 2 caps this invocation at 2 queries (2/3 daily cap used).
    _, r1, _ = run_match_cli(
        region="munnar",
        pois_path=pois_file,
        dry_run=False,
        max_queries=2,
        sleep_s=0.0,
        search_fn=fake_search,
    )
    assert r1["queries_run"] == 2
    assert r1["daily_cap"]["used"] == 2
    assert r1["daily_cap"]["left"] == 1
    assert r1["daily_cap_reached"] is False

    # Run 2: --max 5 cannot exceed remaining daily cap (only 1 more query allowed).
    _, r2, _ = run_match_cli(
        region="munnar",
        pois_path=pois_file,
        dry_run=False,
        max_queries=5,
        sleep_s=0.0,
        search_fn=fake_search,
    )
    assert r2["queries_run"] == 1
    assert r2["daily_cap_reached"] is True
    assert r2["daily_cap"]["used"] == 3
    assert r2["daily_cap"]["left"] == 0
    assert any(item.get("reason") == "daily_cap_reached" for item in r2["pending_queries"])
