"""Offline tests for fetch_engine (no network, no database). Run with:
    python -m unittest tests.test_fetch_engine -v      (or: pytest tests/test_fetch_engine.py)
"""
import json
import unittest
from unittest import mock

from fetch_engine import config, dedup, export, pipeline
from fetch_engine.enrichment import llm_categorize
from fetch_engine.sources import osm_source, wikidata_source

OSM_PAYLOAD = {
    "elements": [
        {"type": "node", "id": 1, "lat": 10.1056, "lon": 77.1266,
         "tags": {"name": "Mattupetty Dam", "tourism": "attraction", "wikidata": "Q6786"}},
        {"type": "way", "id": 2, "center": {"lat": 10.0500, "lon": 77.0600},
         "tags": {"name": "Eravikulam National Park", "boundary": "national_park"}},
        {"type": "node", "id": 3, "lat": 10.0890, "lon": 77.0590,
         "tags": {"name": "Tea Museum", "tourism": "museum"}},
        {"type": "node", "id": 4, "lat": 10.0, "lon": 77.0, "tags": {"tourism": "attraction"}},
        {"type": "node", "id": 5, "lat": 10.2, "lon": 77.2,
         "tags": {"name": "Mystery Spot", "tourism": "attraction"}},
    ]
}

WD_PAYLOAD = {
    "results": {"bindings": [
        {"item": {"value": "http://www.wikidata.org/entity/Q6786"},
         "itemLabel": {"value": "Mattupetty Dam"},
         "itemDescription": {"value": "dam in Kerala"},
         "coord": {"value": "Point(77.12662 10.10561)"},
         "typeLabel": {"value": "dam"}},
        {"item": {"value": "http://www.wikidata.org/entity/Q999"},
         "itemLabel": {"value": "Q999"},
         "coord": {"value": "Point(77.0 10.0)"}},
        {"item": {"value": "http://www.wikidata.org/entity/Q555"},
         "itemLabel": {"value": "Attukad Waterfalls"},
         "coord": {"value": "Point(77.0300 10.0200)"},
         "typeLabel": {"value": "waterfall"}},
    ]}
}


class ParsingTests(unittest.TestCase):
    def test_osm_skips_unnamed_and_uses_center(self):
        pois = osm_source.parse_elements(OSM_PAYLOAD)
        self.assertEqual([p.name for p in pois],
                         ["Mattupetty Dam", "Eravikulam National Park", "Tea Museum", "Mystery Spot"])
        self.assertEqual(pois[1].latitude, 10.05)
        self.assertEqual(pois[0].osm_id, "node/1")

    def test_wikidata_parses_wkt_lon_lat_and_drops_unlabelled(self):
        pois = wikidata_source.parse_bindings(WD_PAYLOAD)
        self.assertEqual({p.wikidata_id for p in pois}, {"Q6786", "Q555"})
        dam = next(p for p in pois if p.wikidata_id == "Q6786")
        self.assertAlmostEqual(dam.latitude, 10.10561)
        self.assertAlmostEqual(dam.longitude, 77.12662)

    def test_queries_contain_bbox(self):
        r = config.REGIONS["munnar"]
        self.assertIn("9.95,76.9,10.25,77.25", osm_source.build_query(r))
        self.assertIn("Point(76.9 9.95)", wikidata_source.build_query(r))


class DedupTests(unittest.TestCase):
    def test_tier1_exact_wikidata_id_and_merge(self):
        raws = osm_source.parse_elements(OSM_PAYLOAD) + wikidata_source.parse_bindings(WD_PAYLOAD)
        pois = dedup.deduplicate(raws)
        dam = [p for p in pois if "Dam" in p.name]
        self.assertEqual(len(dam), 1)
        self.assertEqual(sorted(dam[0].sources), ["osm", "wikidata"])
        self.assertEqual(dam[0].description, "dam in Kerala")
        self.assertEqual(dam[0].osm_id, "node/1")

    def test_tier2_spatial_plus_name(self):
        from fetch_engine.models import RawPOI
        a = RawPOI("osm", "node/9", "Chinnakanal Waterfalls", 10.0, 77.0, osm_id="node/9")
        b = RawPOI("google", "g1", "Chinnakanal Waterfall", 10.0002, 77.0001, google_place_id="g1")
        far = RawPOI("google", "g2", "Chinnakanal Waterfall", 10.01, 77.0, google_place_id="g2")
        diff = RawPOI("google", "g3", "Spice Garden", 10.0001, 77.0, google_place_id="g3")
        pois = dedup.deduplicate([a, b, far, diff])
        self.assertEqual(len(pois), 3)  # a+b merged; far and diff separate

    def test_similarity_properties(self):
        self.assertEqual(dedup.similarity("Tea Museum", "tea museum"), 1.0)
        self.assertLess(dedup.similarity("Tea Museum", "Fort Kochi"), 0.2)
        self.assertAlmostEqual(dedup.haversine_m(10, 77, 10, 77), 0.0)
        self.assertAlmostEqual(dedup.haversine_m(0, 0, 0, 1), 111_195, delta=200)


class CategorizeTests(unittest.TestCase):
    def test_rules(self):
        pois = pipeline.run(config.REGIONS["munnar"],
                            raws=osm_source.parse_elements(OSM_PAYLOAD)
                            + wikidata_source.parse_bindings(WD_PAYLOAD))
        cats = {p.name: p.category for p in pois}
        self.assertEqual(cats["Eravikulam National Park"], "wildlife_reserve")
        self.assertEqual(cats["Tea Museum"], "museum_gallery")
        self.assertEqual(cats["Attukad Waterfalls"], "natural_landscape")
        self.assertIsNone(cats["Mystery Spot"])  # tourism=attraction alone is ambiguous

    def test_llm_response_validation_rejects_bad_answers(self):
        reply = json.dumps({"results": [
            {"i": 0, "category": "viewpoint"},
            {"i": 1, "category": "made_up"},
            {"i": 7, "category": "viewpoint"},
        ]})
        self.assertEqual(llm_categorize.parse_llm_response(reply, 2), {0: "viewpoint"})

    def test_llm_fallback_fills_only_unresolved(self):
        raws = osm_source.parse_elements(OSM_PAYLOAD)
        with mock.patch.object(llm_categorize, "_call_gemini", return_value={0: "natural_landscape", 1: "viewpoint"}) as m:
            pois = pipeline.run(config.REGIONS["munnar"], raws=raws, use_llm=True)
        self.assertEqual(m.call_count, 1)
        cats = {p.name: p.category for p in pois}
        self.assertEqual(cats["Mystery Spot"], "viewpoint")
        self.assertEqual(cats["Tea Museum"], "museum_gallery")  # rule result untouched


class ExportTests(unittest.TestCase):
    def test_recommender_schema_matches_poi_model(self):
        pois = pipeline.run(config.REGIONS["munnar"],
                            raws=osm_source.parse_elements(OSM_PAYLOAD))
        rows = export.to_recommender_json(pois, "munnar")
        self.assertEqual(len(rows), 2)  # ambiguous tourism=attraction POIs excluded
        expected = {"poi_id", "name", "category", "description", "latitude", "longitude",
                    "visit_duration_minutes", "entry_cost", "indoor", "outdoor"}
        for row in rows:
            self.assertEqual(set(row), expected)
        self.assertEqual(rows[0]["poi_id"], "munnar_001")
        self.assertEqual(len({r["poi_id"] for r in rows}), 2)


class ConfigTests(unittest.TestCase):
    def test_bbox_validation(self):
        with self.assertRaises(config.ConfigError):
            config.region_from_bbox("x", "10,77,9,78")
        with self.assertRaises(config.ConfigError):
            config.region_from_bbox("x", "a,b,c,d")
        self.assertEqual(config.region_from_bbox("x", "9,76,10,77").north, 10.0)

    def test_missing_env_fails_loudly(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(config.ConfigError):
                config.require_env("GEMINI_API_KEY")


if __name__ == "__main__":
    unittest.main()
