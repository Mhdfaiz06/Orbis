"""One public address for the app and the simulator (behind Tailscale Funnel or any https tunnel).

    phone -> https://<name>.ts.net -> this proxy (:8090) -> backend :8000
                                                         -> /simproxy/* -> simulator :8100 (prefix removed)

GET /api/mode is passed through with one change: `sim_public_url` becomes "<this page's origin>/simproxy", so a
phone on https talks to the simulator on the same https origin (no mixed content, no CORS). Nothing else is changed,
the backend and the simulator keep running as they are, and the hotspot address (http://<laptop-ip>:8000) keeps
working with its own SIM_PUBLIC_URL. Plain request/response only (the phone app uses no WebSockets or streams).

Usage (repo root):  .venv\\Scripts\\python.exe scripts\\https_proxy.py      (PROXY_PORT, BACKEND_URL, SIM_URL to override)
"""
from __future__ import annotations

import json
import os

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

BACKEND = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
SIM = os.getenv("SIM_URL", "http://127.0.0.1:8100").rstrip("/")
PREFIX = "/simproxy"
PORT = int(os.getenv("PROXY_PORT", "8090"))
HOP = {"host", "connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade", "proxy-authorization",
       "proxy-connection", "content-length", "content-encoding", "accept-encoding"}

client = httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=10.0), follow_redirects=False)


def origin_of(request: Request) -> str:
    host = request.headers.get("x-forwarded-host") or request.headers.get("host", f"localhost:{PORT}")
    proto = request.headers.get("x-forwarded-proto") or ("https" if host.split(":")[0].endswith(".ts.net") else "http")
    return f"{proto}://{host}"


async def proxy(request: Request) -> Response:
    path = request.url.path
    if path == PREFIX or path.startswith(PREFIX + "/"):
        target = SIM + (path[len(PREFIX):] or "/")
    else:
        target = BACKEND + path
    if request.url.query:
        target += "?" + request.url.query
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP}
    headers["x-forwarded-host"] = request.headers.get("host", "")
    try:
        upstream = await client.request(request.method, target, headers=headers, content=await request.body())
    except httpx.HTTPError as exc:
        return Response(json.dumps({"error": {"code": "upstream_unreachable", "message": f"{type(exc).__name__}"}}),
                        status_code=502, media_type="application/json")
    body = upstream.content
    if path == "/api/mode" and upstream.status_code == 200:
        data = upstream.json()
        data["sim_public_url"] = origin_of(request) + PREFIX
        body = json.dumps(data).encode()
    out = [(k, v) for k, v in upstream.headers.multi_items() if k.lower() not in HOP]
    resp = Response(body, status_code=upstream.status_code)
    resp.raw_headers = [(k.encode("latin-1"), v.encode("latin-1")) for k, v in out] + [
        (b"content-length", str(len(body)).encode())]
    return resp


METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]
app = Starlette(routes=[Route("/{path:path}", proxy, methods=METHODS)])

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
