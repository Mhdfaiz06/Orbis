"""HTTP helper: mirror rotation, retries with backoff, and an on-disk cache.

The cache makes demos work offline and lets a partially failed run resume
without re-requesting what already succeeded.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any, Sequence, Union

import requests

from . import config

log = logging.getLogger(__name__)
_RETRY_STATUS = {429, 500, 502, 503, 504}


class FetchError(RuntimeError):
    """Raised when an upstream service cannot be reached or returns an error."""


def _cache_path(namespace: str, payload: str):
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return config.CACHE_DIR / f"{namespace}_{digest}.json"


def _fresh_cache(path) -> bool:
    return path.exists() and (time.time() - path.stat().st_mtime) <= config.CACHE_TTL_S


def request_json(
    method: str,
    url: Union[str, Sequence[str]],
    *,
    namespace: str,
    cache_key: str,
    use_cache: bool = True,
    offline: bool = False,
    refresh: bool = False,
    rounds: int = 3,
    **kwargs: Any,
) -> Any:
    """Perform a request returning JSON.

    - ``url`` may be a list of mirrors; each round tries every mirror in order.
    - A cached response younger than ``CACHE_TTL_S`` is used unless ``refresh``.
    - ``offline=True`` uses the cache (any age) and never touches the network.
    """
    path = _cache_path(namespace, cache_key)
    if offline:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        raise FetchError(
            f"Offline mode: no cached {namespace} response for this query ({path})"
        )
    if use_cache and not refresh and _fresh_cache(path):
        log.info("%s: using cached response", namespace)
        return json.loads(path.read_text(encoding="utf-8"))

    urls = [url] if isinstance(url, str) else list(url)
    headers = {"User-Agent": config.USER_AGENT, **kwargs.pop("headers", {})}
    errors: list[str] = []
    for round_no in range(1, rounds + 1):
        for target in urls:
            try:
                resp = requests.request(
                    method, target, headers=headers,
                    timeout=(config.HTTP_CONNECT_TIMEOUT_S, config.HTTP_TIMEOUT_S), **kwargs
                )
                if resp.status_code in _RETRY_STATUS:
                    raise FetchError(f"HTTP {resp.status_code}")
                resp.raise_for_status()
                data = resp.json()
                remark = data.get("remark", "") if isinstance(data, dict) else ""
                if remark and ("timed out" in remark or "out of memory" in remark):
                    raise FetchError(f"server remark: {remark[:120]}")
                if use_cache:
                    config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps(data), encoding="utf-8")
                return data
            except (requests.RequestException, FetchError, ValueError) as exc:
                msg = f"{target}: {exc}"
                errors.append(msg)
                log.warning("%s round %d/%d failed - %s", namespace, round_no, rounds, msg)
        if round_no < rounds:
            time.sleep(config.RETRY_BACKOFF_S * round_no)
    raise FetchError(
        f"{namespace} failed after {rounds} rounds x {len(urls)} server(s). Last errors: "
        + "; ".join(errors[-3:])
    )
