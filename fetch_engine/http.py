"""HTTP helper with retries and an optional on-disk cache (for offline demos)."""
from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any, Optional

import requests

from . import config

log = logging.getLogger(__name__)
_RETRY_STATUS = {429, 502, 503, 504}


class FetchError(RuntimeError):
    """Raised when an upstream service cannot be reached or returns an error."""


def _cache_path(namespace: str, payload: str):
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return config.CACHE_DIR / f"{namespace}_{digest}.json"


def request_json(
    method: str,
    url: str,
    *,
    namespace: str,
    cache_key: str,
    use_cache: bool = True,
    offline: bool = False,
    retries: int = 3,
    **kwargs: Any,
) -> Any:
    """Perform a request returning JSON.

    ``offline=True`` reads only from the cache and raises ``FetchError`` if the
    entry is missing. Successful live responses are written to the cache.
    """
    path = _cache_path(namespace, cache_key)
    if use_cache and path.exists() and offline:
        return json.loads(path.read_text(encoding="utf-8"))
    if offline:
        raise FetchError(
            f"Offline mode: no cached {namespace} response for this query ({path})"
        )

    headers = {"User-Agent": config.USER_AGENT, **kwargs.pop("headers", {})}
    last: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.request(
                method, url, headers=headers, timeout=config.HTTP_TIMEOUT_S, **kwargs
            )
            if resp.status_code in _RETRY_STATUS:
                raise FetchError(f"{namespace}: HTTP {resp.status_code}")
            resp.raise_for_status()
            data = resp.json()
            if use_cache:
                config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(data), encoding="utf-8")
            return data
        except (requests.RequestException, FetchError, ValueError) as exc:
            last = exc
            log.warning("%s attempt %d/%d failed: %s", namespace, attempt, retries, exc)
            if attempt < retries:
                time.sleep(2 ** attempt)
    raise FetchError(f"{namespace} request failed after {retries} attempts: {last}")
