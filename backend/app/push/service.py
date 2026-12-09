"""Web push: VAPID key, phone subscriptions (in memory) and delivery.

Set up when VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY are set and the optional package `pywebpush` is installed;
otherwise GET /api/push/key answers 503 and nothing is pushed (the app still polls GET /api/notifications).
A dead subscription (HTTP 404 or 410) is removed and never stops delivery to the others.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from typing import Callable, Optional

logger = logging.getLogger(__name__)

NOT_SET_UP = "Push notifications are not set up on this server."


class PushService:
    def __init__(self, public_key: str, private_key: str, subject: str, send_fn: Callable[..., object]) -> None:
        self.public_key = public_key
        self._private_key = private_key
        self._subject = subject
        self._send_fn = send_fn
        self._subs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def subscribe(self, subscription: dict) -> None:
        with self._lock:
            self._subs[subscription["endpoint"]] = subscription

    @property
    def count(self) -> int:
        return len(self._subs)

    def send(self, message: dict) -> int:
        """Push `message` ({title, body, tag}) to every subscription; returns how many were delivered."""

        with self._lock:
            subs = list(self._subs.values())
        delivered = 0
        for sub in subs:
            try:
                self._send_fn(subscription_info=sub, data=json.dumps(message), vapid_private_key=self._private_key,
                              vapid_claims={"sub": self._subject})
                delivered += 1
            except Exception as e:  # one dead phone must not stop the others
                status = getattr(getattr(e, "response", None), "status_code", None)
                if status in (404, 410):
                    with self._lock:
                        self._subs.pop(sub["endpoint"], None)
                    logger.info("Push subscription gone (%s); removed.", status)
                else:
                    logger.warning("Push delivery failed: %s", e)
        return delivered


def make_push_service() -> tuple[Optional[PushService], str]:
    """(service, "") when push is set up, else (None, the reason in plain words)."""

    public, private = (os.getenv("VAPID_PUBLIC_KEY") or "").strip(), (os.getenv("VAPID_PRIVATE_KEY") or "").strip()
    if not public or not private:
        return None, NOT_SET_UP
    try:
        from pywebpush import webpush  # optional dependency
    except ImportError:
        logger.warning("VAPID keys are set but pywebpush is not installed; push is off.")
        return None, f"{NOT_SET_UP} (pywebpush is not installed)"
    subject = (os.getenv("VAPID_SUBJECT") or "mailto:orbis@example.invalid").strip()
    return PushService(public, private, subject, webpush), ""
