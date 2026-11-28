import { Fragment, useMemo } from "react";
import {
  buildTree,
  flatten,
  flowSteps,
  isError,
  isFallback,
  ms,
  stageLabel,
  startMs,
  usedProvider,
  type FlowStep,
  type Span,
  type Trace,
} from "./model";

type Item = { kind: "root" | "end" } | { kind: "step"; step: FlowStep };

const isGroup = (item: Item) => item.kind === "step" && item.step.children.length > 0;
const keyOf = (item: Item) => (item.kind === "step" ? `${item.step.stage}-${item.step.spans[0].span_id}` : item.kind);

/**
 * The request as a flow: request -> steps -> response. Flat steps run left to right and wrap; a step that called
 * other steps is a full-width group with its own flow inside, joined by a downward connector.
 */
export function FlowGraph({
  trace,
  selected,
  onSelect,
}: {
  trace: Trace;
  selected: string | null;
  onSelect: (span: Span) => void;
}) {
  const tree = useMemo(() => buildTree(trace), [trace]);
  const rootNode = tree.length === 1 && tree[0].span.stage === "http.request" ? tree[0] : null;
  const steps = useMemo(() => flowSteps(rootNode ? rootNode.children : tree), [rootNode, tree]);
  const items: Item[] = [
    ...(rootNode ? [{ kind: "root" } as Item] : []),
    ...steps.map((step) => ({ kind: "step", step }) as Item),
    ...(rootNode ? [{ kind: "end" } as Item] : []),
  ];

  const render = (item: Item) => {
    if (item.kind === "root" && rootNode) {
      return (
        <div className="flow-item" role="listitem">
          <Box title={`${trace.method} ${trace.path}`} code="http.request" spans={[rootNode.span]} selected={selected} onSelect={onSelect} kind="edge" />
        </div>
      );
    }
    if (item.kind === "end") {
      return (
        <div className={trace.status && trace.status >= 400 ? "flow-item flow-end bad" : "flow-item flow-end"} role="listitem">
          <span className="mono">{trace.status ?? "?"}</span>
          <span className="small">{ms(trace.duration)}</span>
        </div>
      );
    }
    return item.kind === "step" ? <StepNode step={item.step} selected={selected} onSelect={onSelect} /> : null;
  };

  if (!items.length) return <p className="small muted">No steps recorded.</p>;

  return (
    <div className="flow" role="list" aria-label="Request flow">
      <Chain items={items} render={render} />
    </div>
  );
}

/** Items with connectors: an arrow between flat items, a downward connector around groups. */
function Chain({ items, render }: { items: Item[]; render: (item: Item) => JSX.Element | null }) {
  return (
    <>
      {items.map((item, i) => (
        <Fragment key={keyOf(item)}>
          {i > 0 && (isGroup(item) || isGroup(items[i - 1]) ? <Down /> : <Arrow />)}
          {render(item)}
        </Fragment>
      ))}
    </>
  );
}

function StepNode({ step, selected, onSelect }: { step: FlowStep; selected: string | null; onSelect: (s: Span) => void }) {
  const box = <Box title={stageLabel(step.stage)} code={step.stage} spans={step.spans} selected={selected} onSelect={onSelect} />;

  if (!step.children.length) {
    return (
      <div className="flow-item" role="listitem">
        {box}
      </div>
    );
  }

  const inner: Item[] = step.children.map((child) => ({ kind: "step", step: child }));
  return (
    <div className="flow-group" role="listitem">
      {box}
      <div className="flow-inner" role="list" aria-label={`Inside ${stageLabel(step.stage)}`}>
        <Chain items={inner} render={(item) => (item.kind === "step" ? <StepNode step={item.step} selected={selected} onSelect={onSelect} /> : null)} />
      </div>
    </div>
  );
}

function Down() {
  return (
    <span className="flow-down" aria-hidden="true">
      <svg viewBox="0 0 12 18" width="12" height="18">
        <path d="M6 0v14M1 9l5 6 5-6" fill="none" stroke="currentColor" strokeWidth="1.5" />
      </svg>
    </span>
  );
}

function Box({
  title,
  code,
  spans,
  selected,
  onSelect,
  kind,
}: {
  title: string;
  code: string;
  spans: Span[];
  selected: string | null;
  onSelect: (s: Span) => void;
  kind?: "edge";
}) {
  const total = spans.reduce((sum, s) => sum + s.duration_ms, 0);
  const error = spans.some(isError);
  const fallback = spans.some(isFallback);
  const used = [...new Set(spans.map(usedProvider).filter(Boolean))].join(", ");
  const on = spans.some((s) => s.span_id === selected);
  const classes = ["flow-box"];
  if (kind) classes.push(kind);
  if (on) classes.push("on");
  if (error) classes.push("is-error");
  else if (fallback) classes.push("is-fallback");

  return (
    <button
      type="button"
      className={classes.join(" ")}
      aria-pressed={on}
      onClick={() => onSelect(spans.find((s) => s.span_id !== selected) ?? spans[0])}
      title={spans.length > 1 ? "Click again for the next call" : undefined}
    >
      <span className="flow-title">
        {title}
        {spans.length > 1 && <span className="count"> ×{spans.length}</span>}
      </span>
      <span className="flow-code mono">{code}</span>
      <span className="flow-meta">
        <span className="mono">{ms(total)}</span>
        {used && <span className="tag">{used}</span>}
        {error && <span className="tag is-error">error</span>}
        {!error && fallback && <span className="tag is-fallback">fallback</span>}
      </span>
    </button>
  );
}

function Arrow() {
  return (
    <span className="flow-arrow" aria-hidden="true">
      <svg viewBox="0 0 24 12" width="24" height="12">
        <path d="M0 6h20M15 1l6 5-6 5" fill="none" stroke="currentColor" strokeWidth="1.5" />
      </svg>
    </span>
  );
}

/** Every span on one time axis, indented by nesting. */
export function Waterfall({ trace, selected, onSelect }: { trace: Trace; selected: string | null; onSelect: (s: Span) => void }) {
  const rows = useMemo(() => flatten(buildTree(trace)), [trace]);
  const total = Math.max(trace.end - trace.start, 1);
  const ticks = [0, 0.25, 0.5, 0.75, 1];

  return (
    <div className="waterfall" aria-label="Timing">
      <div className="wf-row wf-axis" aria-hidden="true">
        <span className="wf-label" />
        <span className="wf-track">
          {ticks.map((t) => (
            <span key={t} className="wf-tick" style={{ left: `${t * 100}%` }}>
              {ms(total * t)}
            </span>
          ))}
        </span>
      </div>
      {rows.map(({ span, depth }) => {
        const left = ((startMs(span) - trace.start) / total) * 100;
        const width = Math.max((span.duration_ms / total) * 100, 0.4);
        const classes = ["wf-bar"];
        if (isError(span)) classes.push("is-error");
        else if (isFallback(span)) classes.push("is-fallback");
        return (
          <button
            key={span.span_id}
            type="button"
            className={span.span_id === selected ? "wf-row on" : "wf-row"}
            aria-pressed={span.span_id === selected}
            onClick={() => onSelect(span)}
          >
            <span className="wf-label" style={{ paddingLeft: `${Math.min(depth, 5) * 12}px` }}>
              {stageLabel(span.stage)}
            </span>
            <span className="wf-track">
              <span className={classes.join(" ")} style={{ left: `${Math.min(left, 99.6)}%`, width: `${Math.min(width, 100 - Math.min(left, 99.6))}%` }} />
              <span className="wf-time mono">{ms(span.duration_ms)}</span>
            </span>
          </button>
        );
      })}
    </div>
  );
}
