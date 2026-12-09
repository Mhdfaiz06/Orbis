import { useCallback, useEffect, useRef, useState } from "react";
import { API_URL } from "@shared/api";
import example from "./exampleTraces.json";
import type { ProvidersResponse, Span } from "./model";

export type Connection = "example" | "connecting" | "live" | "polling" | "paused" | "offline";

const MAX_SPANS = 5000;
const POLL_MS = 5000;

const EXAMPLE = example as unknown as { spans: Span[]; providers: ProvidersResponse };

function merge(current: Span[], incoming: Span[]): Span[] {
  const seen = new Set(current.map((s) => s.span_id));
  const added = incoming.filter((s) => !seen.has(s.span_id));
  if (!added.length) return current;
  const next = current.concat(added);
  return next.length > MAX_SPANS ? next.slice(next.length - MAX_SPANS) : next;
}

/**
 * Spans and providers for the Pipeline page. Live: one GET /api/traces, then WS /ws/traces; if the socket fails,
 * GET /api/traces every 5 s. Example mode: a recorded real session (src/pipeline/exampleTraces.json).
 * While paused, new spans are counted but not shown.
 */
export function useTraces(example: boolean) {
  const [spans, setSpans] = useState<Span[]>(example ? EXAMPLE.spans : []);
  const [providers, setProviders] = useState<ProvidersResponse | null>(example ? EXAMPLE.providers : null);
  const [connection, setConnection] = useState<Connection>(example ? "example" : "connecting");
  const [paused, setPaused] = useState(false);
  const [waiting, setWaiting] = useState(0);
  const buffer = useRef<Span[]>([]);
  const pausedRef = useRef(false);
  const hiddenBefore = useRef(0);

  const take = useCallback((incoming: Span[]) => {
    if (pausedRef.current) {
      buffer.current = merge(buffer.current, incoming);
      setWaiting(buffer.current.length);
      return;
    }
    setSpans((current) => merge(current, incoming.filter((s) => Date.parse(s.started_at) >= hiddenBefore.current)));
  }, []);

  const loadProviders = useCallback(async () => {
    if (example) return;
    try {
      const response = await fetch(`${API_URL}/api/providers`);
      if (response.ok) setProviders((await response.json()) as ProvidersResponse);
    } catch {
      // The connection state already says the backend is unreachable.
    }
  }, [example]);

  useEffect(() => {
    if (example) return;
    let closed = false;
    let socket: WebSocket | null = null;
    let poll: number | undefined;

    const fetchAll = async () => {
      try {
        const response = await fetch(`${API_URL}/api/traces?limit=${MAX_SPANS}`);
        if (!response.ok) throw new Error(String(response.status));
        take((await response.json()) as Span[]);
        return true;
      } catch {
        return false;
      }
    };

    const startPolling = () => {
      if (closed || poll !== undefined) return;
      setConnection((c) => (c === "paused" ? c : "polling"));
      poll = window.setInterval(async () => {
        const ok = await fetchAll();
        if (!closed) setConnection((c) => (c === "paused" ? c : ok ? "polling" : "offline"));
      }, POLL_MS);
    };

    (async () => {
      const ok = await fetchAll();
      if (closed) return;
      if (!ok) {
        setConnection("offline");
        startPolling();
        return;
      }
      loadProviders();
      try {
        // API_URL is "" when the console is served by the backend (same origin): use the page's own address.
        socket = new WebSocket(`${(API_URL || window.location.origin).replace(/^http/, "ws")}/ws/traces`);
        socket.onopen = () => !closed && setConnection((c) => (c === "paused" ? c : "live"));
        socket.onmessage = (event) => {
          try {
            take([JSON.parse(event.data) as Span]);
          } catch {
            // A malformed message is skipped; the next GET fills any gap.
          }
        };
        socket.onerror = () => startPolling();
        socket.onclose = () => startPolling();
      } catch {
        startPolling();
      }
    })();

    return () => {
      closed = true;
      if (poll !== undefined) window.clearInterval(poll);
      if (socket) {
        socket.onclose = null;
        socket.close();
      }
    };
  }, [example, take, loadProviders]);

  const togglePause = useCallback(() => {
    const next = !pausedRef.current;
    pausedRef.current = next;
    setPaused(next);
    if (!next) {
      const held = buffer.current;
      buffer.current = [];
      setWaiting(0);
      setSpans((current) => merge(current, held));
    }
  }, []);

  const clear = useCallback(() => {
    hiddenBefore.current = Date.now();
    buffer.current = [];
    setWaiting(0);
    setSpans([]);
  }, []);

  return {
    spans,
    providers,
    connection: paused && !example ? ("paused" as Connection) : connection,
    paused,
    waiting,
    togglePause,
    clear,
    refreshProviders: loadProviders,
  };
}
