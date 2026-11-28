import { useEffect, useMemo, useRef, useState } from "react";
import { clock, groupTraces, ms, stageStats, type Span } from "./model";
import { ProviderDetail, ProviderMap } from "./ProviderMap";
import { applyFilters, RequestList, StageStats, type Filters } from "./RequestList";
import { SpanInspector } from "./SpanInspector";
import { FlowGraph, Waterfall } from "./TraceView";
import { useTraces, type Connection } from "./useTraces";
import "./pipeline.css";

const CONNECTION_TEXT: Record<Connection, string> = {
  example: "Recorded example session (no backend)",
  connecting: "Connecting to the backend",
  live: "Live",
  polling: "Polling every 5 s (live stream unavailable)",
  paused: "Paused",
  offline: "Could not reach the backend. Check that it is running.",
};

/** Every backend request and what happened inside it, the providers behind each step, and stage timings. */
export function PipelineView({ example }: { example: boolean }) {
  const data = useTraces(example);
  const [filters, setFilters] = useState<Filters>({ text: "", hidePolling: true, errorsOnly: false, stage: null });
  const [traceId, setTraceId] = useState<string | null>(null);
  const [spanId, setSpanId] = useState<string | null>(null);
  const [providerId, setProviderId] = useState<string | null>(null);
  const [follow, setFollow] = useState(true);
  const detail = useRef<HTMLDivElement>(null);

  const traces = useMemo(() => groupTraces(data.spans), [data.spans]);
  const shown = useMemo(() => applyFilters(traces, filters), [traces, filters]);
  const providers = data.providers?.providers ?? [];

  // Follow the newest request until one is picked.
  useEffect(() => {
    if (follow && shown.length && shown[0].id !== traceId) {
      setTraceId(shown[0].id);
      setSpanId(null);
    }
  }, [follow, shown, traceId]);

  const trace = traces.find((t) => t.id === traceId) ?? null;
  const span = trace ? (trace.spans.find((s) => s.span_id === spanId) ?? trace.root ?? trace.spans[0]) : null;
  const stats = useMemo(() => stageStats(shown.flatMap((t) => t.spans)), [shown]);
  const used = useMemo(
    () => new Set(providers.filter((p) => trace?.spans.some((s) => p.stages.includes(s.stage))).map((p) => p.id)),
    [providers, trace],
  );
  const provider = providers.find((p) => p.id === providerId) ?? null;

  function pickTrace(id: string) {
    setFollow(false);
    setTraceId(id);
    setSpanId(null);
  }

  function pickSpan(s: Span) {
    setSpanId(s.span_id);
    if (window.matchMedia("(max-width: 1023px)").matches) {
      detail.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  function filterStage(stage: string) {
    setFilters({ ...filters, stage, hidePolling: false });
    setFollow(true);
  }

  return (
    <main className="pipeline">
      <div className="pl-bar">
        <div>
          <h2>Pipeline</h2>
          <p className="small muted">Every backend request, the steps inside it and the provider behind each step.</p>
        </div>
        <div className="pl-controls">
          <span className={`conn ${data.connection}`} role="status">
            <span className="state" aria-hidden="true" />
            {CONNECTION_TEXT[data.connection]}
            {data.paused && data.waiting > 0 && ` (${data.waiting} new steps waiting)`}
          </span>
          {!example && (
            <button type="button" className="secondary" onClick={data.togglePause}>
              {data.paused ? "Resume" : "Pause"}
            </button>
          )}
          <button
            type="button"
            className="secondary"
            onClick={() => {
              data.clear();
              setTraceId(null);
              setFollow(true);
            }}
          >
            Clear
          </button>
          {!example && (
            <button type="button" className="secondary" onClick={data.refreshProviders}>
              Refresh providers
            </button>
          )}
          {!follow && (
            <button type="button" className="link" onClick={() => setFollow(true)}>
              Follow newest
            </button>
          )}
        </div>
      </div>

      <section className="pl-section" aria-label="Providers">
        <h3 className="pl-h">Providers</h3>
        {providers.length ? (
          <ProviderMap providers={providers} spans={data.spans} selected={providerId} highlighted={used} onSelect={setProviderId} />
        ) : (
          <p className="small muted">{data.connection === "offline" ? "Providers are not available." : "Loading providers."}</p>
        )}
        {provider && (
          <ProviderDetail
            provider={provider}
            switching={data.providers?.switching ?? "restart"}
            onStage={filterStage}
            onClose={() => setProviderId(null)}
          />
        )}
      </section>

      <div className="pl-grid">
        <RequestList traces={shown} total={traces.length} selected={traceId} onSelect={pickTrace} filters={filters} onFilters={setFilters} />

        <div className="pl-main">
          {trace ? (
            <>
              <section className="pl-card" aria-label="Selected request">
                <div className="pl-card-head trace-head">
                  <h3 className="mono">
                    {trace.method} {trace.path}
                    {trace.query && <span className="muted">?{trace.query}</span>}
                  </h3>
                  <span className="small muted mono">
                    {trace.status ?? "—"} · {ms(trace.duration)} · {clock(trace.start)} · trace {trace.id}
                  </span>
                </div>
                <p className="small muted">Click a step for its input, output and provider. Boxes inside a step are work it called.</p>
                <FlowGraph trace={trace} selected={span?.span_id ?? null} onSelect={pickSpan} />
                <h4 className="pl-sub">Timing</h4>
                <Waterfall trace={trace} selected={span?.span_id ?? null} onSelect={pickSpan} />
              </section>
              <div ref={detail}>
                {span && <SpanInspector span={span} trace={trace} providers={providers} onProvider={setProviderId} onSelect={pickSpan} />}
              </div>
            </>
          ) : (
            <section className="pl-card">
              <p className="small muted">No request selected.</p>
            </section>
          )}
        </div>
      </div>

      <StageStats stats={stats} onStage={filterStage} />
    </main>
  );
}
