import json
import unittest
from types import SimpleNamespace
from unittest import mock

from fetch_engine import config, dedup, export, filters, pipeline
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
        self.assertEqual(len(pois), 3)

    def test_tier3_same_name_with_wikidata_within_2km(self):
        from fetch_engine.models import RawPOI
        peak = RawPOI("osm", "node/1", "Meesapulimala", 10.0, 77.0, osm_id="node/1")
        wd = RawPOI("wikidata", "Q1", "Meesapulimala", 10.0099, 77.0, wikidata_id="Q1")
        far = RawPOI("wikidata", "Q2", "Meesapulimala", 10.05, 77.0, wikidata_id="Q2")
        pois = dedup.deduplicate([peak, wd, far])
        self.assertEqual(len(pois), 2)
        self.assertEqual(sorted(pois[0].sources), ["osm", "wikidata"])

    def test_tier3_generic_names_without_wikidata_stay_separate(self):
        from fetch_engine.models import RawPOI
        a = RawPOI("osm", "node/1", "Photo Point", 10.0, 77.0, osm_id="node/1")
        b = RawPOI("osm", "node/2", "photo point", 10.005, 77.0, osm_id="node/2")
        self.assertEqual(len(dedup.deduplicate([a, b])), 2)

    def test_tier3_national_park_matches_by_name_alone(self):
        from fetch_engine.models import RawPOI
        node = RawPOI("osm", "node/1", "Eravikulam National Park", 10.15, 77.05, osm_id="node/1",
                      hints=["tourism=attraction"])
        rel = RawPOI("osm", "relation/2", "Eravikulam National Park", 10.20, 77.08, osm_id="relation/2",
                     wikidata_id="Q1194252", hints=["boundary=national_park"])
        [park] = dedup.deduplicate([node, rel])
        self.assertEqual(park.wikidata_id, "Q1194252")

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
        self.assertIsNone(cats["Mystery Spot"])

    def test_rules_match_wikidata_labels_with_spaces(self):
        poi = SimpleNamespace(name="Some Shola", hints=["National Park"])
        self.assertEqual(llm_categorize.rule_category(poi), "wildlife_reserve")

    def test_worship_word_in_name_beats_weak_tag(self):
        poi = SimpleNamespace(name="St Jude church", hints=["leisure=garden"])
        self.assertEqual(llm_categorize.rule_category(poi), "worship_site")

    def test_adventure_keywords_in_name_and_description(self):
        cases = [
            SimpleNamespace(name="Jeep Safari", hints=["tourism=attraction"], description=None),
            SimpleNamespace(
                name="Tiger Caves - Trekking to Nakshatrakuthu Waterfalls",
                hints=["tourism=attraction"],
                description=None,
            ),
            SimpleNamespace(name="Sunrise Trek Point", hints=["tourism=attraction"], description=None),
            SimpleNamespace(
                name="Pottas Fun Farm",
                hints=["tourist attraction"],
                description="Nature spot with fish spa and bamboo rafting.",
            ),
            SimpleNamespace(
                name="Hilltop Hub",
                hints=["tourism=attraction"],
                description="Popular spot for outdoor adventure activities and kayaking.",
            ),
        ]
        for poi in cases:
            self.assertEqual(llm_categorize.rule_category(poi), "adventure_sports", poi.name)

    def test_generic_attractions_without_adventure_evidence_stay_uncategorised(self):
        for poi in (
            SimpleNamespace(name="Mystery Spot", hints=["tourism=attraction"], description=None),
            SimpleNamespace(name="Echo Point", hints=["tourism=attraction"], description="Scenic hill point."),
            SimpleNamespace(name="Street Market Corner", hints=["tourism=attraction"], description="Busy area."),
        ):
            self.assertIsNone(llm_categorize.rule_category(poi), poi.name)

    def test_worship_subcategory_from_tag_then_name(self):
        def sub(name, hints):
            return llm_categorize.worship_subcategory(SimpleNamespace(name=name, hints=hints))

        self.assertEqual(sub("St Mary's", ["amenity=place_of_worship", "religion=christian"]), "church")
        self.assertEqual(sub("Juma Masjid", ["amenity=place_of_worship"]), "mosque")
        self.assertEqual(sub("Sree Subramanya Kshetram", []), "temple")
        self.assertEqual(sub("Mount Carmel", ["church building"]), "church")
        self.assertIsNone(sub("CSI Munnar", ["amenity=place_of_worship"]))

    def test_subcategory_set_only_for_worship_sites_and_exported(self):
        from fetch_engine.models import RawPOI
        raws = [RawPOI("osm", "node/1", "Juma Masjid Munnar", 10.0, 77.0, osm_id="node/1",
                       hints=["amenity=place_of_worship", "religion=muslim"]),
                RawPOI("osm", "node/2", "Tea Museum", 10.1, 77.1, osm_id="node/2", hints=["tourism=museum"])]
        pois = pipeline.run(config.REGIONS["munnar"], raws=raws)
        rows = {r["name"]: r for r in export.to_recommender_json(pois, "munnar")}
        self.assertEqual((rows["Juma Masjid Munnar"]["category"], rows["Juma Masjid Munnar"]["subcategory"]),
                         ("religious", "mosque"))
        self.assertIsNone(rows["Tea Museum"]["subcategory"])

    def test_llm_may_answer_skip_and_place_is_dropped(self):
        reply = json.dumps({"results": [{"i": 0, "category": "skip"}, {"i": 1, "category": "made_up"}]})
        self.assertEqual(llm_categorize.parse_llm_response(reply, 2), {0: "skip"})

        raws = osm_source.parse_elements(OSM_PAYLOAD)
        with mock.patch.object(llm_categorize, "_call_gemini", return_value={0: "natural_landscape", 1: "skip"}):
            pois = pipeline.run(config.REGIONS["munnar"], raws=raws, use_llm=True)
        names = {p.name for p in pois}
        self.assertNotIn("Mystery Spot", names)
        self.assertIn("Mattupetty Dam", names)
        self.assertIn("Tea Museum", names)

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
        self.assertEqual(cats["Tea Museum"], "museum_gallery")


class FilterTests(unittest.TestCase):
    def test_exclusion_reasons(self):
        self.assertIn("parking", filters.exclusion_reason("Matha parking"))
        self.assertIn("resort", filters.exclusion_reason("The Fog Resort & Spa"))
        self.assertIn("stay", filters.exclusion_reason("Munnar Stay Place"))
        self.assertIn("shop", filters.exclusion_reason("FISH SHOP"))
        self.assertEqual(filters.exclusion_reason("Point #9"), "placeholder name")
        self.assertIsNotNone(filters.exclusion_reason("Tea"))
        self.assertIn("school", filters.exclusion_reason("St. Mary's Higher Secondary School"))
        self.assertIn("college", filters.exclusion_reason("Mar Baselios College of Engineering"))
        self.assertEqual(filters.exclusion_reason("LFGHS Munnar"), "school acronym in name")
        self.assertIn("Part of", filters.exclusion_reason("Part of Mount Carmel Church"))
        self.assertIsNone(filters.exclusion_reason("Ghss viewpoint road"))
        self.assertIsNone(filters.exclusion_reason("Mount Carmel Church"))

    def test_real_places_are_kept(self):
        for name in ("Spice Garden", "Top Station", "Kundala Dam", "Photo Point", "Eravikulam National Park",
                     "Workshop Church"):
            self.assertIsNone(filters.exclusion_reason(name), name)

    def test_pipeline_drops_and_logs(self):
        from fetch_engine.models import RawPOI
        raws = [RawPOI("osm", "node/1", "church parking", 10.0, 77.0, osm_id="node/1", hints=["leisure=park"]),
                RawPOI("osm", "node/2", "Tea Museum", 10.1, 77.1, osm_id="node/2", hints=["tourism=museum"])]
        with self.assertLogs("fetch_engine.filters", level="INFO") as logs:
            pois = pipeline.run(config.REGIONS["munnar"], raws=raws)
        self.assertEqual([p.name for p in pois], ["Tea Museum"])
        self.assertTrue(any("church parking" in line and "parking" in line for line in logs.output))


class ExportTests(unittest.TestCase):
    def test_recommender_schema_matches_poi_model(self):
        pois = pipeline.run(config.REGIONS["munnar"],
                            raws=osm_source.parse_elements(OSM_PAYLOAD))
        rows = export.to_recommender_json(pois, "munnar")
        self.assertEqual(len(rows), 2)
        expected = {"poi_id", "name", "category", "subcategory", "wikidata_id", "description", "latitude", "longitude",
                    "visit_duration_minutes", "entry_cost", "indoor", "outdoor"}
        for row in rows:
            self.assertEqual(set(row), expected)
        self.assertEqual(rows[0]["poi_id"], "munnar_001")
        self.assertEqual(len({r["poi_id"] for r in rows}), 2)

    def test_recommender_json_preserves_optional_external_ids(self):
        from fetch_engine.models import POI

        pois = [
            POI(
                name="KDHP Tea Museum",
                latitude=10.0889,
                longitude=77.0595,
                sources=["osm", "google"],
                osm_id="node/3",
                wikidata_id="Q123",
                google_place_id="ChIJ_tea_1",
                category="museum_gallery",
            ),
            POI(
                name="Echo Point",
                latitude=10.1200,
                longitude=77.1900,
                sources=["osm"],
                osm_id="node/99",
                category="viewpoint",
            ),
        ]

        default_rows = {r["name"]: r for r in export.to_recommender_json(pois, "munnar")}
        self.assertEqual(default_rows["KDHP Tea Museum"]["google_place_id"], "ChIJ_tea_1")
        self.assertNotIn("osm_id", default_rows["KDHP Tea Museum"])
        self.assertNotIn("poi_key", default_rows["Echo Point"])
        self.assertNotIn("google_place_id", default_rows["Echo Point"])

        with_ids = {r["name"]: r for r in export.to_recommender_json(pois, "munnar", include_ids=True)}
        self.assertEqual(with_ids["KDHP Tea Museum"]["google_place_id"], "ChIJ_tea_1")
        self.assertEqual(with_ids["KDHP Tea Museum"]["osm_id"], "node/3")
        self.assertEqual(with_ids["KDHP Tea Museum"]["poi_key"], "osm:node/3")
        self.assertEqual(with_ids["Echo Point"]["poi_key"], "osm:node/99")
        self.assertEqual(with_ids["Echo Point"]["osm_id"], "node/99")
        self.assertNotIn("google_place_id", with_ids["Echo Point"])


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
