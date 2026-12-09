"""Serve the built front ends from the backend: traveller app at `/`, monitoring console at `/console/`, API at `/api`.

`mount_frontends(app, repo_root)` installs one catch-all, as the router's `default` handler, which Starlette calls
only when no route matched at all (a path that matches with the wrong method still gets its normal 405 first, and
404s raised inside routes are untouched). The catch-all:

- `/api` and `/api/...`: the standard JSON error envelope, `404 not_found`, never HTML (any method);
- `/console` and `/console/...` (GET/HEAD): a file from `dashboard/dist`, else `dashboard/dist/index.html`;
- anything else (GET/HEAD): a file from `app/dist`, else `app/dist/index.html` (SPA deep links);
- a missing file under `assets/` or with an extension, a path that resolves outside the dist folder, or a dist folder
  that is not built: the normal 404.

The plain JSON `/` of `create_app()` is registered only when `app/dist` is not built (see `frontend_built`), so dev
mode is unchanged. `sw.js` is sent with `Cache-Control: no-cache` and `Service-Worker-Allowed: /`; hashed files in
`assets/` are cached for a year; `index.html` is always revalidated.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from starlette.requests import Request
from starlette.responses import FileResponse, Response

logger = logging.getLogger(__name__)

APP_DIST = ("app", "dist")
CONSOLE_DIST = ("dashboard", "dist")
CONSOLE_PREFIX = "/console"
LONG_CACHE = "public, max-age=31536000, immutable"


def dist_dir(repo_root: Path, parts: tuple[str, str]) -> Optional[Path]:
    """The dist folder when it is built (has index.html), else None."""

    folder = Path(repo_root, *parts)
    return folder.resolve() if (folder / "index.html").is_file() else None


def frontend_built(repo_root: Path) -> bool:
    return dist_dir(repo_root, APP_DIST) is not None


def _api_not_found(path: str) -> Response:
    from .api.routes import _error_body  # late import: api.routes imports most of the app

    return _error_body(404, "not_found", "This address is not part of the Orbis API.", {"path": path})


def _resolve(dist: Path, relative: str) -> Optional[Path]:
    """The file for `relative` inside `dist`, or None if it is missing or escapes the folder."""

    try:
        candidate = (dist / relative).resolve()
    except (OSError, ValueError):
        return None

    if candidate != dist and not candidate.is_relative_to(dist):
        return None

    return candidate if candidate.is_file() else None


def _escapes(dist: Path, relative: str) -> bool:
    try:
        candidate = (dist / relative).resolve()
    except (OSError, ValueError):
        return True

    return candidate != dist and not candidate.is_relative_to(dist)


def _file_response(path: Path, relative: str) -> FileResponse:
    headers = {}

    if path.name == "sw.js":
        headers = {"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"}
    elif path.name == "index.html":
        headers = {"Cache-Control": "no-cache"}
    elif relative.startswith("assets/"):
        headers = {"Cache-Control": LONG_CACHE}

    return FileResponse(path, headers=headers)


def _serve_spa(dist: Path, relative: str) -> Optional[Response]:
    """A file, the SPA index for a deep link, or None for a real 404."""

    relative = relative.lstrip("/")

    if _escapes(dist, relative):
        return None

    if relative:
        found = _resolve(dist, relative)

        if found is not None:
            return _file_response(found, relative)

        last = relative.rsplit("/", 1)[-1]

        if relative.startswith("assets/") or "." in last:
            return None

    return _file_response(dist / "index.html", "index.html")


def mount_frontends(app: FastAPI, repo_root: Path) -> None:
    """Install the catch-all. Call it at the end of create_app(), after every router."""

    app_dist = dist_dir(repo_root, APP_DIST)
    console_dist = dist_dir(repo_root, CONSOLE_DIST)
    fallback = app.router.default

    logger.info("Front ends: app %s, console %s", "served at /" if app_dist else "not built",
                "served at /console/" if console_dist else "not built")

    async def catch_all(scope, receive, send):
        if scope["type"] != "http":
            await fallback(scope, receive, send)
            return

        path = scope.get("path") or "/"

        if path == "/api" or path.startswith("/api/"):
            await _api_not_found(path)(scope, receive, send)
            return

        response: Optional[Response] = None

        if Request(scope).method in ("GET", "HEAD"):
            if path == CONSOLE_PREFIX or path.startswith(CONSOLE_PREFIX + "/"):
                if console_dist is not None:
                    response = _serve_spa(console_dist, path[len(CONSOLE_PREFIX):])
            elif app_dist is not None:
                response = _serve_spa(app_dist, path)

        if response is None:
            await fallback(scope, receive, send)
            return

        await response(scope, receive, send)

    app.router.default = catch_all
