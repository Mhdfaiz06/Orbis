"""Front ends served by the backend (backend/app/static_serving.py) with fake dist folders."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.static_serving import frontend_built, mount_frontends

APP_INDEX = "<!doctype html><title>app</title>"
CONSOLE_INDEX = "<!doctype html><title>console</title>"


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    _write(root / "app/dist/index.html", APP_INDEX)
    _write(root / "app/dist/assets/index-abc123.js", "console.log('app')")
    _write(root / "app/dist/sw.js", "self.addEventListener('fetch', () => {})")
    _write(root / "app/dist/manifest.webmanifest", '{"name": "Orbis"}')
    _write(root / "dashboard/dist/index.html", CONSOLE_INDEX)
    _write(root / "dashboard/dist/assets/index-def456.js", "console.log('console')")
    _write(tmp_path / "secret.txt", "do not serve")
    return root


def _client(root):
    app = FastAPI()

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.post("/api/plan")
    def plan():
        return {"ok": True}

    mount_frontends(app, root)
    return TestClient(app)


def test_root_serves_the_app(repo):
    response = _client(repo).get("/")

    assert response.status_code == 200
    assert response.text == APP_INDEX
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-cache"


def test_console_serves_the_dashboard(repo):
    client = _client(repo)

    for path in ("/console/", "/console", "/console/pipeline/deep"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.text == CONSOLE_INDEX, path

    asset = client.get("/console/assets/index-def456.js")
    assert asset.status_code == 200
    assert "console" in asset.text
    assert "immutable" in asset.headers["cache-control"]


def test_deep_link_serves_the_app_index(repo):
    response = _client(repo).get("/some/deep/link")

    assert response.status_code == 200
    assert response.text == APP_INDEX


def test_app_files_by_exact_path(repo):
    client = _client(repo)

    assert client.get("/manifest.webmanifest").json() == {"name": "Orbis"}
    asset = client.get("/assets/index-abc123.js")
    assert asset.status_code == 200
    assert "immutable" in asset.headers["cache-control"]


def test_missing_asset_is_a_real_404(repo):
    client = _client(repo)

    assert client.get("/assets/gone.js").status_code == 404
    assert client.get("/missing-icon.png").status_code == 404


def test_unknown_api_path_is_the_json_envelope(repo):
    client = _client(repo)

    for method, path in (("GET", "/api/unknown"), ("POST", "/api/nope/deeper"), ("GET", "/api")):
        response = client.request(method, path)
        assert response.status_code == 404, path
        assert response.headers["content-type"].startswith("application/json"), path
        assert response.json()["error"]["code"] == "not_found", path


def test_known_api_routes_are_untouched(repo):
    client = _client(repo)

    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/plan").status_code == 405  # wrong method still 405, not the catch-all


@pytest.mark.parametrize("path", ["/..%2F..%2Fsecret.txt", "/console/..%2F..%2F..%2Fsecret.txt", "/%2E%2E/secret.txt"])
def test_path_traversal_is_refused(repo, path):
    response = _client(repo).get(path)

    assert response.status_code == 404
    assert "do not serve" not in response.text


def test_service_worker_headers(repo):
    response = _client(repo).get("/sw.js")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["service-worker-allowed"] == "/"


def test_without_dist_folders_nothing_is_served(tmp_path):
    client = _client(tmp_path)

    assert not frontend_built(tmp_path)
    assert client.get("/").status_code == 404
    assert client.get("/console/").status_code == 404
    assert client.get("/api/unknown").json()["error"]["code"] == "not_found"


def test_post_to_a_page_path_is_not_served(repo):
    assert _client(repo).post("/some/page").status_code in (404, 405)


def test_real_app_keeps_api_behaviour(client):
    """create_app(): unknown /api paths use the envelope; a wrong method is still 405; /api/health is unchanged."""

    assert client.get("/api/does-not-exist").json()["error"]["code"] == "not_found"
    assert client.get("/api/plan").status_code == 405
    health = client.get("/api/health").json()
    assert health["status"] == "ok" and "itinerary_store" in health
    assert client.get("/health").json() == {"status": "ok", "service": "backend"}
