"""Offline tests for fetch_engine network resilience (mirrors, cache, partial results, file input)."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import requests

from fetch_engine import config, http, pipeline
from fetch_engine.http import FetchError
from fetch_engine.sources import osm_source, wikidata_source

REGION = config.REGIONS["munnar"]


def _resp(status=200, payload=None):
    r = mock.Mock()
    r.status_code = status
    r.json.return_value = payload if payload is not None else {}
    if status >= 400:
        r.raise_for_status.side_effect = requests.HTTPError(f"{status}")
    else:
        r.raise_for_status.return_value = None
    return r


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = mock.patch.object(config, "CACHE_DIR", Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        s = mock.patch("time.sleep")
        s.start()
        self.addCleanup(s.stop)

    def test_rotates_to_next_mirror_after_502(self):
        calls = []

        def fake(method, url, **kw):
            calls.append(url)
            return _resp(502) if url == "https://a" else _resp(200, {"elements": [1]})

        with mock.patch("requests.request", side_effect=fake):
            data = http.request_json("POST", ["https://a", "https://b"], namespace="t", cache_key="k")
        self.assertEqual(data, {"elements": [1]})
        self.assertEqual(calls, ["https://a", "https://b"])

    def test_all_mirrors_fail_raises_with_details(self):
        with mock.patch("requests.request", return_value=_resp(504)):
            with self.assertRaises(FetchError) as ctx:
                http.request_json("GET", ["https://a", "https://b"], namespace="t", cache_key="k", rounds=2)
        self.assertIn("2 rounds", str(ctx.exception))
        self.assertIn("504", str(ctx.exception))

    def test_overpass_timeout_remark_is_a_failure(self):
        bad = _resp(200, {"elements": [], "remark": "runtime error: Query timed out"})
        with mock.patch("requests.request", return_value=bad):
            with self.assertRaises(FetchError):
                http.request_json("GET", "https://a", namespace="t", cache_key="k", rounds=1)

    def test_fresh_cache_skips_network_and_refresh_bypasses(self):
        with mock.patch("requests.request", return_value=_resp(200, {"v": 1})) as m:
            http.request_json("GET", "https://a", namespace="t", cache_key="k")
            http.request_json("GET", "https://a", namespace="t", cache_key="k")
            self.assertEqual(m.call_count, 1)
            http.request_json("GET", "https://a", namespace="t", cache_key="k", refresh=True)
            self.assertEqual(m.call_count, 2)

    def test_stale_cache_refetched_but_offline_still_uses_it(self):
        with mock.patch("requests.request", return_value=_resp(200, {"v": 1})):
            http.request_json("GET", "https://a", namespace="t", cache_key="k")
        path = http._cache_path("t", "k")
        old = time.time() - config.CACHE_TTL_S - 10
        import os
        os.utime(path, (old, old))
        with mock.patch("requests.request", return_value=_resp(200, {"v": 2})) as m:
            self.assertEqual(http.request_json("GET", "https://a", namespace="t", cache_key="k"), {"v": 2})
            self.assertEqual(m.call_count, 1)
        os.utime(path, (old, old))
        self.assertEqual(
            http.request_json("GET", "https://a", namespace="t", cache_key="k", offline=True), {"v": 2}
        )


class OsmFetchTests(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(config, "OVERPASS_GROUP_DELAY_S", 0)
        p.start()
        self.addCleanup(p.stop)

    def test_group_queries_are_small_and_cover_bbox(self):
        for group in osm_source.GROUPS:
            q = osm_source.build_group_query(REGION, group)
            self.assertIn("9.95,76.9,10.25,77.25", q)
            self.assertEqual(q.count("nwr["), 1)

    def test_partial_failure_returns_what_succeeded(self):
        good = {"elements": [{"type": "node", "id": 1, "lat": 10.1, "lon": 77.1,
                              "tags": {"name": "A Falls", "tourism": "attraction"}}]}

        def fake(method, url, **kw):
            if 'nwr["tourism"' in kw["data"]["data"]:
                return good
            raise FetchError("HTTP 502")

        with mock.patch.object(osm_source, "request_json", side_effect=fake):
            with self.assertLogs("fetch_engine.sources.osm_source", "WARNING") as logs:
                pois = osm_source.fetch(REGION)
        self.assertEqual([p.name for p in pois], ["A Falls"])
        self.assertTrue(any("PARTIAL" in line for line in logs.output))

    def test_gives_up_early_when_first_two_groups_fail(self):
        with mock.patch.object(osm_source, "request_json", side_effect=FetchError("down")) as m:
            with self.assertRaises(FetchError):
                osm_source.fetch(REGION)
        self.assertEqual(m.call_count, 2)

    def test_total_failure_raises_with_fallback_hint(self):
        with mock.patch.object(osm_source, "request_json", side_effect=FetchError("down")):
            with self.assertRaises(FetchError) as ctx:
                osm_source.fetch(REGION)
        self.assertIn("--osm-json", str(ctx.exception))

    def test_same_element_in_two_groups_counted_once(self):
        el = {"type": "node", "id": 7, "lat": 10.0, "lon": 77.0,
              "tags": {"name": "X", "tourism": "attraction", "historic": "monument"}}
        with mock.patch.object(osm_source, "request_json", return_value={"elements": [el]}):
            self.assertEqual(len(osm_source.fetch(REGION)), 1)


class FileInputTests(unittest.TestCase):
    def test_osm_and_wikidata_files_feed_the_pipeline(self):
        with tempfile.TemporaryDirectory() as d:
            osm = Path(d, "osm.json")
            osm.write_text(json.dumps({"elements": [
                {"type": "node", "id": 1, "lat": 10.1, "lon": 77.1,
                 "tags": {"name": "Tea Museum", "tourism": "museum"}}]}))
            wd = Path(d, "wd.json")
            wd.write_text(json.dumps({"results": {"bindings": []}}))
            pois = pipeline.run(REGION, osm_json=osm, wikidata_json=wd)
        self.assertEqual([(p.name, p.category) for p in pois], [("Tea Museum", "museum_gallery")])

    def test_wrong_file_shape_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d, "bad.json")
            bad.write_text("{}")
            with self.assertRaises(FetchError):
                osm_source.load_file(bad)
            with self.assertRaises(FetchError):
                wikidata_source.load_file(bad)
            with self.assertRaises(FetchError):
                osm_source.load_file(Path(d, "missing.json"))


if __name__ == "__main__":
    unittest.main()
