import { useState } from "react";
import { isError, isFallback, ms, providerFor, stageAbout, stageLabel, startMs, usedProvider, type Provider, type Span, type Trace } from "./model";

const HIGHLIGHT = new Set(["mode", "routing_source", "fallback", "fallback_reason", "warning", "error", "rejected", "status", "sources"]);

export function SpanInspector({
  span,
  trace,
  providers,
  onProvider,
  onSelect,
}: {
  span: Span;
  trace: Trace;
  providers: Provider[];
  onProvider: (id: string) => void;
  onSelect: (span: Span) => void;
}) {
  const provider = providerFor(span.stage, providers);
  const used = usedProvider(span);
  const parent = span.parent_id ? trace.spans.find((s) => s.span_id === span.parent_id) : undefined;
  const children = trace.spans.filter((s) => s.parent_id === span.span_id);
  const offset = startMs(span) - trace.start;

  return (
    <section className="pl-card inspector" aria-label="Step details">
      <div className="pl-card-head">
        <h3>{stageLabel(span.stage)}</h3>
        <span className={isError(span) ? "tag is-error" : isFallback(span) ? "tag is-fallback" : "tag"}>
          {isError(span) ? "error" : isFallback(span) ? "fallback" : span.status}
        </span>
      </div>
      {stageAbout(span.stage) && <p className="small">{stageAbout(span.stage)}</p>}

      <dl className="facts">
        <div>
          <dt>stage</dt>
          <dd className="mono">{span.stage}</dd>
        </div>
        <div>
          <dt>component</dt>
          <dd className="mono">{span.component}</dd>
        </div>
        <div>
          <dt>duration</dt>
          <dd className="mono">{ms(span.duration_ms)}</dd>
        </div>
        <div>
          <dt>started</dt>
          <dd className="mono">
            +{ms(offset)} ({new Date(startMs(span)).toLocaleTimeString("en-GB", { hour12: false })})
          </dd>
        </div>
        {provider && (
          <div>
            <dt>provider</dt>
            <dd>
              <button type="button" className="link" onClick={() => onProvider(provider.id)}>
                {provider.label}: {provider.mode.current}
              </button>
              {used && <span className="mono"> (used {used})</span>}
            </dd>
          </div>
        )}
        <div>
          <dt>trace</dt>
          <dd className="mono">{span.trace_id}</dd>
        </div>
        <div>
          <dt>span</dt>
          <dd className="mono">{span.span_id}</dd>
        </div>
        {parent && (
          <div>
            <dt>inside</dt>
            <dd>
              <button type="button" className="link" onClick={() => onSelect(parent)}>
                {stageLabel(parent.stage)}
              </button>
            </dd>
          </div>
        )}
        {children.length > 0 && (
          <div>
            <dt>contains</dt>
            <dd className="links">
              {children.map((c) => (
                <button key={c.span_id} type="button" className="link" onClick={() => onSelect(c)}>
                  {stageLabel(c.stage)}
                </button>
              ))}
            </dd>
          </div>
        )}
      </dl>

      <JsonBlock title="Input" value={span.input} />
      <JsonBlock title="Output" value={span.output} />
      <JsonBlock title="Meta" value={span.meta} />
      <p className="small muted">Payloads are truncated to 2 KB and secret-looking keys are redacted by the backend.</p>
    </section>
  );
}

function JsonBlock({ title, value }: { title: string; value: unknown }) {
  const [copied, setCopied] = useState(false);
  const empty = value === null || value === undefined || (typeof value === "object" && Object.keys(value as object).length === 0);

  async function copy() {
    try {
      await navigator.clipboard.writeText(JSON.stringify(value, null, 2));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  }

  return (
    <div className="json-block">
      <div className="json-head">
        <p className="small label">{title}</p>
        {!empty && (
          <button type="button" className="link" onClick={copy}>
            {copied ? "Copied" : "Copy"}
          </button>
        )}
      </div>
      {empty ? <p className="small muted">Nothing recorded.</p> : <JsonNode value={value} depth={0} />}
    </div>
  );
}

function JsonNode({ name, value, depth }: { name?: string; value: unknown; depth: number }) {
  const [open, setOpen] = useState(depth < 2);
  const key = name !== undefined && <span className={HIGHLIGHT.has(name) ? "jk hl" : "jk"}>{name}: </span>;

  if (value !== null && typeof value === "object") {
    const entries = Array.isArray(value) ? value.map((v, i) => [String(i), v] as const) : Object.entries(value as Record<string, unknown>);
    const summary = Array.isArray(value) ? `[${entries.length}]` : `{${entries.length}}`;
    return (
      <div className="jn">
        <button type="button" className="jt" aria-expanded={open} onClick={() => setOpen(!open)}>
          <span className="caret" aria-hidden="true">{open ? "−" : "+"}</span>
          {key}
          <span className="jm">{summary}</span>
        </button>
        {open && (
          <div className="jc">
            {entries.slice(0, 200).map(([k, v]) => (
              <JsonNode key={k} name={k} value={v} depth={depth + 1} />
            ))}
            {entries.length > 200 && <p className="small muted">{entries.length - 200} more not shown.</p>}
          </div>
        )}
      </div>
    );
  }

  const kind = value === null ? "jnull" : typeof value === "number" ? "jnum" : typeof value === "boolean" ? "jbool" : "jstr";
  const text = typeof value === "string" ? `"${value}"` : String(value);

  return (
    <div className="jn leaf">
      {key}
      <span className={kind}>{text}</span>
    </div>
  );
}
