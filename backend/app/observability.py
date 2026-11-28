from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import threading
import time
import uuid
from collections import deque
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterator, Optional

logger = logging.getLogger(__name__)

MAX_PAYLOAD_CHARS = 2048

_REDACT_MARKERS = ("key", "token", "authorization", "password", "secret")

_current_trace_id: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "orbis_trace_id", default=None
)
_current_span_id: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "orbis_span_id", default=None
)


def new_id() -> str:
    return uuid.uuid4().hex[:16]


def redact(value: Any) -> Any:
    """Replace values of secret-looking keys, recursively."""

    if isinstance(value, dict):
        return {
            k: "***" if any(m in str(k).lower() for m in _REDACT_MARKERS) else redact(v)
            for k, v in value.items()
        }

    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]

    return value


def truncate(value: Any, limit: int = MAX_PAYLOAD_CHARS) -> Any:
    """Keep payloads small: oversize values become a truncated JSON preview."""

    if value is None:
        return None

    value = redact(value)
    text = json.dumps(value, default=str, ensure_ascii=False)

    if len(text) <= limit:
        return json.loads(text)

    return {"_truncated": True, "_chars": len(text), "preview": text[:limit]}


@dataclass
class SpanRecord:
    trace_id: str
    span_id: str
    parent_id: Optional[str]
    stage: str
    component: str
    status: str = "ok"
    started_at: str = ""
    duration_ms: float = 0.0
    input: Any = None
    output: Any = None
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class TraceStore:
    """Thread-safe ring buffer with async subscribers for the WebSocket."""

    def __init__(self, maxlen: int = 2000) -> None:
        self._spans: deque[dict] = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []

    def add(self, record: dict) -> None:
        with self._lock:
            self._spans.append(record)
            subscribers = list(self._subscribers)

        for loop, queue in subscribers:
            try:
                loop.call_soon_threadsafe(self._offer, queue, record)
            except RuntimeError:
                logger.warning("Dropping trace subscriber with a closed event loop.")
                self.unsubscribe(queue)

    @staticmethod
    def _offer(queue: asyncio.Queue, record: dict) -> None:
        try:
            queue.put_nowait(record)
        except asyncio.QueueFull:
            logger.warning("Trace subscriber queue full; dropping span %s.", record.get("span_id"))

    def list(self, trace_id: Optional[str] = None, limit: int = 200) -> list[dict]:
        with self._lock:
            spans = list(self._spans)

        if trace_id:
            spans = [s for s in spans if s["trace_id"] == trace_id]

        return spans[-limit:] if limit > 0 else spans

    def subscribe(self, maxsize: int = 1000) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=maxsize)

        with self._lock:
            self._subscribers.append((asyncio.get_running_loop(), queue))

        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        with self._lock:
            self._subscribers = [(l, q) for l, q in self._subscribers if q is not queue]

    def clear(self) -> None:
        with self._lock:
            self._spans.clear()


_store = TraceStore()


def get_trace_store() -> TraceStore:
    return _store


def configure_trace_store(maxlen: int) -> TraceStore:
    global _store
    _store = TraceStore(maxlen=maxlen)
    return _store


def current_trace_id() -> Optional[str]:
    return _current_trace_id.get()


def record_span(record: dict) -> None:
    """Store a span; never raises (logs the failure instead)."""

    try:
        get_trace_store().add(record)
    except Exception:
        logger.exception("Failed to record trace span %s.", record.get("stage"))


class _SpanHandle:
    """Mutable view of the running span; set .output / .meta inside the block."""

    def __init__(self, record: SpanRecord) -> None:
        self._record = record
        self.output: Any = None
        self.meta: dict = {}

    @property
    def trace_id(self) -> str:
        return self._record.trace_id

    @property
    def span_id(self) -> str:
        return self._record.span_id


@contextmanager
def trace(trace_id: Optional[str] = None) -> Iterator[str]:
    """Bind a trace id for all spans opened in this block.

    Inside a trace that is already bound (e.g. the HTTP request's, see TraceMiddleware), the block joins it, so the
    work a request causes is one trace under its `http.request` span.
    """

    tid = trace_id or _current_trace_id.get() or new_id()
    token = _current_trace_id.set(tid)

    try:
        yield tid
    finally:
        _current_trace_id.reset(token)


@contextmanager
def span(
    stage: str,
    *,
    component: str = "backend",
    input: Any = None,
    meta: Optional[dict] = None,
) -> Iterator[_SpanHandle]:
    trace_id = _current_trace_id.get() or new_id()
    record = SpanRecord(
        trace_id=trace_id,
        span_id=new_id(),
        parent_id=_current_span_id.get(),
        stage=stage,
        component=component,
        started_at=datetime.now(timezone.utc).isoformat(),
        meta=dict(meta or {}),
    )
    handle = _SpanHandle(record)
    token = _current_span_id.set(record.span_id)
    started = time.perf_counter()

    try:
        yield handle
    except Exception as e:
        record.status = "error"
        record.meta["error"] = f"{type(e).__name__}: {e}"
        raise
    finally:
        _current_span_id.reset(token)
        record.duration_ms = round((time.perf_counter() - started) * 1000, 2)

        try:
            record.input = truncate(input)
            record.output = truncate(handle.output)
            record.meta.update(handle.meta)
        except Exception:
            logger.exception("Failed to serialise trace payload for %s.", stage)
            record.input = record.output = {"_error": "payload not serialisable"}

        record_span(record.to_dict())


@contextmanager
def stage_hook(name: str) -> Iterator[dict]:
    """Adapter for the scheduler's StageHook: yields a dict used as span output."""

    info: dict = {}

    with span(name, component="scheduler") as s:
        s.output = info
        yield info


# HTTP requests

UNTRACED_PATHS = ("/api/traces", "/trace", "/ws/", "/docs", "/openapi.json", "/redoc", "/favicon.ico")


class TraceMiddleware:
    """One `http.request` span per API call (method, path, query, status), as the root of that call's trace.

    Plain ASGI so the bound trace and span ids reach the endpoint (sync endpoints run in a thread with a copy of the
    context). The trace id is returned in the `X-Trace-Id` header. Trace endpoints themselves are not traced, so
    reading traces does not fill the buffer.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")

        if scope["type"] != "http" or scope.get("method") == "OPTIONS" or path.startswith(UNTRACED_PATHS):
            await self.app(scope, receive, send)
            return

        query = scope.get("query_string", b"").decode("latin-1")
        info = {"method": scope.get("method"), "path": path, "query": query}
        status = {"code": 500}

        with trace() as trace_id:
            with span("http.request", component="http", input=info) as handle:
                async def send_with_trace(message):
                    if message["type"] == "http.response.start":
                        status["code"] = message["status"]
                        message.setdefault("headers", [])
                        message["headers"] = list(message["headers"]) + [(b"x-trace-id", trace_id.encode())]

                    await send(message)

                try:
                    await self.app(scope, receive, send_with_trace)
                finally:
                    handle.output = {"status": status["code"]}

                    if status["code"] >= 500:
                        handle._record.status = "error"
                        handle.meta["error"] = f"HTTP {status['code']}"
