// Spans from GET /api/traces and WS /ws/traces, grouped into requests, flows and stats for the Pipeline page.

export interface Span {
  trace_id: string;
  span_id: string;
  parent_id: string | null;
  stage: string;
  component: string;
  status: string;
  started_at: string;
  duration_ms: number;
  input: unknown;
  output: unknown;
  meta: Record<string, unknown>;
}

export interface Choice {
  env: string | null;
  current: string;
  options: string[];
  automatic?: boolean;
}

export interface Provider {
  id: string;
  label: string;
  role: string;
  stages: string[];
  mode: Choice;
  fallback: Choice | null;
  status: "ok" | "warning" | "error";
  note: string;
  details: Record<string, unknown>;
}

export interface ProvidersResponse {
  switching: string;
  providers: Provider[];
}

export interface Trace {
  id: string;
  spans: Span[];
  root: Span | null;
  start: number;
  end: number;
  duration: number;
  method: string;
  path: string;
  query: string;
  status: number | null;
  error: boolean;
  fallback: boolean;
  polling: boolean;
}

/** Human names, in pipeline order (also the order of the stats table). */
export const STAGES: [string, string, string][] = [
  ["http.request", "HTTP request", "One API call as the backend saw it: method, path, status and total time."],
  ["request.received", "Request received", "The planner read the request and its settings."],
  ["fetch.pois", "Load places", "Verified places for the region from the place data file, with curated overrides."],
  ["recommend.shortlist", "Shortlist", "Deterministic pre-filter: interests, opening hours, budget, distance and variety."],
  ["recommend.llm", "Rank places", "The ranking provider orders the shortlist and explains each pick. It can only use given ids."],
  ["recommend.validate", "Validate ranking", "Every ranked id must be in the shortlist and every field in the schema, or the reply is rejected."],
  ["adapter", "Convert for scheduler", "Recommendations become scheduler places with hours, costs and durations from data."],
  ["routing.matrix", "Travel times", "Travel-time matrix for the start and every candidate, from the routing provider or its cache."],
  ["schedule.phase1", "Build days", "Greedy insertion builds a feasible first plan."],
  ["schedule.alns", "Improve plan", "Adaptive large neighbourhood search improves the score within the constraints."],
  ["schedule.local_search", "Polish plan", "Local search and the exact reorder of each day."],
  ["routing.route", "Road shape", "The road geometry of one day for the map."],
  ["validate.itinerary", "Check itinerary", "Grounding and feasibility check: names, coordinates, hours and budget come from data."],
  ["store.save", "Save version", "The result is stored as a new version (parent, source and summary)."],
  ["response", "Response", "The response body was built."],
  ["edit.request", "Edit request", "An edit, undo or restore arrived with the version it is based on."],
  ["edit.apply", "Apply edit", "The scheduler applies the operation; an infeasible edit stops here with its violations."],
  ["edit.rebuild_day", "Rebuild day", "The changed day is re-timed and checked against hours and the day window."],
  ["edit.validate", "Check edit", "The edited itinerary is checked again before it can be stored."],
  ["edit.suggest", "Suggest replacements", "Replacements from the stored ranking and shortlist; no language model call."],
  ["conditions.fetch", "Fetch weather", "Hourly forecast from the weather provider, or the labelled fallback."],
  ["conditions.evaluate", "Evaluate conditions", "Opening hours, seasons, crowds and weather for every stop."],
  ["monitor.tick", "Monitor run", "A scheduled or manual check of one or more itineraries."],
  ["monitor.ingest", "Gather inputs", "Head version, forecast, closures and condition data."],
  ["monitor.impact", "Find impacts", "Rain, fog, closures, delays and crowds that touch upcoming stops."],
  ["monitor.decide", "Decide", "Propose, or skip: no impact, already proposed or declined before."],
  ["monitor.propose", "Build proposal", "A dry run of the scheduler; nothing is stored."],
  ["monitor.validate", "Check proposal", "The proposal must be feasible and leave no stop in the bad window."],
  ["monitor.notify", "Store proposal", "The proposal waits for the traveller's Accept or Decline."],
  ["monitor.accept", "Accept proposal", "The previewed plan becomes a new version from the monitor."],
  ["monitor.decline", "Decline proposal", "The proposal is closed and not made again."],
  ["n8n.sync", "n8n weather sync", "The backend sends the watched places to the n8n Cloud webhook; its rain windows go to the agent."],
  ["agent.update", "Environmental update", "An outside report (closure, rain, delay) sent to the agent."],
  ["agent.impact", "Impact analyzer", "Which stops of the trip the report touches, by place and time."],
  ["agent.constraints", "Constraint generator", "Remove, avoid, reopen, avoid rain or shift for a delay."],
  ["agent.apply", "Apply constraints", "Closures are registered and reported rain is set; repeats add nothing."],
  ["agent.replan", "Replanner", "The monitor's check over the whole trip, as a dry run."],
  ["agent.validate", "Agent check", "No closed or unverified stop, no scheduler violation, user stops kept."],
  ["agent.notify", "Store or reject", "A valid plan waits for Accept; an invalid one is rejected and not stored."],
  ["agent.impact", "Find impact (legacy)", "Legacy replan route: which visits the disruption touches."],
  ["replan.alns", "Repair day (legacy)", "Legacy replan route: ALNS repair of the rest of the day."],
  ["notify", "Notify (legacy)", "Legacy replan route: result summary."],
];

const LABEL = new Map(STAGES.map(([id, label]) => [id, label]));
const ABOUT = new Map(STAGES.map(([id, , about]) => [id, about]));
const ORDER = new Map(STAGES.map(([id], i) => [id, i]));

export const stageLabel = (stage: string) => LABEL.get(stage) ?? stage;
export const stageAbout = (stage: string) => ABOUT.get(stage) ?? "";
export const stageOrder = (stage: string) => ORDER.get(stage) ?? STAGES.length;

const POLLING = [/^\/api\/proposals$/, /^\/api\/itineraries\/[^/]+\/head$/, /^\/api\/health$/];

const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});

export const startMs = (s: Span) => Date.parse(s.started_at);

/** The provider value a span reports (ranking mode, routing source, weather source), if any. */
export function usedProvider(s: Span): string | null {
  const meta = obj(s.meta);
  const input = obj(s.input);
  const output = obj(s.output);

  if (typeof meta.routing_source === "string") return meta.routing_source;
  if (s.stage === "recommend.llm") return String(meta.mode ?? input.mode ?? "") || null;
  if (s.stage === "conditions.fetch" && output.sources && typeof output.sources === "object") {
    const values = [...new Set(Object.values(output.sources as Record<string, string>))];
    return values.length ? values.join("+") : null;
  }
  if (s.stage === "monitor.ingest" && typeof output.weather === "string") return output.weather;
  return null;
}

/** A fallback or warning happened in this span (labelled by the backend, never silent). */
export function isFallback(s: Span): boolean {
  const meta = obj(s.meta);
  const used = usedProvider(s) ?? "";
  return Boolean(meta.fallback) || Boolean(meta.warning) || used.includes("fallback") || used.includes("climatology") || used === "haversine";
}

export function isError(s: Span): boolean {
  if (s.status !== "ok") return true;
  if (s.stage === "http.request") return (Number(obj(s.output).status) || 0) >= 500;
  return false;
}

export function groupTraces(spans: Span[]): Trace[] {
  const byTrace = new Map<string, Span[]>();
  for (const s of spans) {
    const list = byTrace.get(s.trace_id);
    if (list) list.push(s);
    else byTrace.set(s.trace_id, [s]);
  }

  const traces: Trace[] = [];
  for (const [id, list] of byTrace) {
    list.sort((a, b) => startMs(a) - startMs(b));
    const root = list.find((s) => s.stage === "http.request") ?? null;
    const start = Math.min(...list.map(startMs));
    const end = Math.max(...list.map((s) => startMs(s) + s.duration_ms));
    const input = obj(root?.input);
    const path = typeof input.path === "string" ? input.path : stageLabel(list[0].stage);
    const method = typeof input.method === "string" ? input.method : "";
    const status = root ? Number(obj(root.output).status) || null : null;
    traces.push({
      id,
      spans: list,
      root,
      start,
      end,
      duration: root ? root.duration_ms : end - start,
      method,
      path,
      query: typeof input.query === "string" ? input.query : "",
      status,
      error: list.some(isError),
      fallback: list.some(isFallback),
      polling: method === "GET" && POLLING.some((re) => re.test(path)),
    });
  }

  return traces.sort((a, b) => b.start - a.start);
}

export interface TreeNode {
  span: Span;
  children: TreeNode[];
}

export function buildTree(trace: Trace): TreeNode[] {
  const nodes = new Map(trace.spans.map((s) => [s.span_id, { span: s, children: [] as TreeNode[] }]));
  const roots: TreeNode[] = [];

  for (const node of nodes.values()) {
    const parent = node.span.parent_id ? nodes.get(node.span.parent_id) : undefined;
    if (parent) parent.children.push(node);
    else roots.push(node);
  }

  const sort = (list: TreeNode[]) => {
    list.sort((a, b) => startMs(a.span) - startMs(b.span));
    list.forEach((n) => sort(n.children));
  };
  sort(roots);
  return roots;
}

/** One box in the flow graph: consecutive siblings with the same stage are merged (e.g. two "Road shape" calls). */
export interface FlowStep {
  stage: string;
  spans: Span[];
  children: FlowStep[];
}

export function flowSteps(nodes: TreeNode[]): FlowStep[] {
  const steps: FlowStep[] = [];

  for (const node of nodes) {
    const last = steps[steps.length - 1];
    if (last && last.stage === node.span.stage && node.children.length === 0 && last.children.length === 0) {
      last.spans.push(node.span);
    } else {
      steps.push({ stage: node.span.stage, spans: [node.span], children: flowSteps(node.children) });
    }
  }

  return steps;
}

export function flatten(nodes: TreeNode[], depth = 0, out: { span: Span; depth: number }[] = []) {
  for (const n of nodes) {
    out.push({ span: n.span, depth });
    flatten(n.children, depth + 1, out);
  }
  return out;
}

export interface StageStat {
  stage: string;
  calls: number;
  median: number;
  max: number;
  errors: number;
  fallbacks: number;
}

export function stageStats(spans: Span[]): StageStat[] {
  const by = new Map<string, Span[]>();
  for (const s of spans) {
    const list = by.get(s.stage);
    if (list) list.push(s);
    else by.set(s.stage, [s]);
  }

  return [...by.entries()]
    .map(([stage, list]) => {
      const d = list.map((s) => s.duration_ms).sort((a, b) => a - b);
      return {
        stage,
        calls: list.length,
        median: d[Math.floor((d.length - 1) / 2)],
        max: d[d.length - 1],
        errors: list.filter(isError).length,
        fallbacks: list.filter(isFallback).length,
      };
    })
    .sort((a, b) => stageOrder(a.stage) - stageOrder(b.stage) || a.stage.localeCompare(b.stage));
}

export function providerFor(stage: string, providers: Provider[]): Provider | undefined {
  return providers.find((p) => p.stages.includes(stage));
}

export function ms(value: number): string {
  if (value >= 10_000) return `${(value / 1000).toFixed(1)} s`;
  if (value >= 1000) return `${(value / 1000).toFixed(2)} s`;
  if (value >= 10) return `${Math.round(value)} ms`;
  return `${value.toFixed(1)} ms`;
}

export function clock(t: number): string {
  return new Date(t).toLocaleTimeString("en-GB", { hour12: false });
}
