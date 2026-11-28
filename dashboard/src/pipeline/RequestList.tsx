import { clock, ms, stageLabel, type StageStat, type Trace } from "./model";

export interface Filters {
  text: string;
  hidePolling: boolean;
  errorsOnly: boolean;
  stage: string | null;
}

/** Long ids (itineraries, proposals) shortened for the list; the full path is in the tooltip and the trace header. */
export function shortPath(path: string): string {
  return path.replace(/(p_)?[0-9a-f]{12,}/g, (id) => `${id.slice(0, id.startsWith("p_") ? 8 : 6)}…`);
}

export function applyFilters(traces: Trace[], f: Filters): Trace[] {
  const needle = f.text.trim().toLowerCase();
  return traces.filter((t) => {
    if (f.hidePolling && t.polling) return false;
    if (f.errorsOnly && !t.error && !(t.status && t.status >= 400)) return false;
    if (f.stage && !t.spans.some((s) => s.stage === f.stage)) return false;
    if (needle && !`${t.method} ${t.path} ${t.query} ${t.spans.map((s) => s.stage).join(" ")}`.toLowerCase().includes(needle)) return false;
    return true;
  });
}

export function RequestList({
  traces,
  total,
  selected,
  onSelect,
  filters,
  onFilters,
}: {
  traces: Trace[];
  total: number;
  selected: string | null;
  onSelect: (id: string) => void;
  filters: Filters;
  onFilters: (f: Filters) => void;
}) {
  return (
    <section className="pl-card requests" aria-label="Requests">
      <div className="pl-card-head">
        <h3>Requests</h3>
        <span className="small muted">
          {traces.length} of {total}
        </span>
      </div>
      <div className="request-filters">
        <label className="field">
          <span>Search</span>
          <input
            type="search"
            value={filters.text}
            placeholder="/api/plan, monitor, routing"
            onChange={(e) => onFilters({ ...filters, text: e.target.value })}
          />
        </label>
        <div className="filter-row">
          <label className="check">
            <input type="checkbox" checked={filters.hidePolling} onChange={(e) => onFilters({ ...filters, hidePolling: e.target.checked })} />
            Hide polling
          </label>
          <label className="check">
            <input type="checkbox" checked={filters.errorsOnly} onChange={(e) => onFilters({ ...filters, errorsOnly: e.target.checked })} />
            Problems only
          </label>
        </div>
        {filters.stage && (
          <p className="small">
            Requests that ran <strong>{stageLabel(filters.stage)}</strong>{" "}
            <button type="button" className="link" onClick={() => onFilters({ ...filters, stage: null })}>
              Show all
            </button>
          </p>
        )}
      </div>
      {traces.length === 0 ? (
        <p className="small muted empty">No requests yet. Use the planner and they appear here.</p>
      ) : (
        <ul className="request-list">
          {traces.slice(0, 300).map((t) => {
            const bad = (t.status ?? 0) >= 400 || t.error;
            return (
              <li key={t.id}>
                <button
                  type="button"
                  className={t.id === selected ? "request on" : "request"}
                  aria-pressed={t.id === selected}
                  onClick={() => onSelect(t.id)}
                >
                  <span className="request-line">
                    <span className="method mono">{t.method || "—"}</span>
                    <span className="path mono" title={t.path}>
                      {shortPath(t.path)}
                    </span>
                  </span>
                  <span className="request-line small">
                    <span className={bad ? "code mono bad" : "code mono"}>{t.status ?? "—"}</span>
                    <span className="mono">{ms(t.duration)}</span>
                    <span className="mono muted">{clock(t.start)}</span>
                    <span className="muted">{t.spans.length - (t.root ? 1 : 0)} steps</span>
                    {t.fallback && <span className="tag is-fallback">fallback</span>}
                    {t.error && <span className="tag is-error">error</span>}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

export function StageStats({ stats, onStage }: { stats: StageStat[]; onStage: (stage: string) => void }) {
  const longest = Math.max(1, ...stats.map((s) => s.median));

  return (
    <section className="pl-card stats" aria-label="Stages">
      <div className="pl-card-head">
        <h3>Stages</h3>
        <span className="small muted">over the requests shown above</span>
      </div>
      {stats.length === 0 ? (
        <p className="small muted">No steps yet.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th scope="col">Stage</th>
              <th scope="col" className="num">Calls</th>
              <th scope="col" className="bar-col">Median</th>
              <th scope="col" className="num">Max</th>
              <th scope="col" className="num">Problems</th>
            </tr>
          </thead>
          <tbody>
            {stats.map((s) => (
              <tr key={s.stage}>
                <th scope="row">
                  <button type="button" className="link" onClick={() => onStage(s.stage)}>
                    {stageLabel(s.stage)}
                  </button>
                  <span className="mono stage-code">{s.stage}</span>
                </th>
                <td className="num mono">{s.calls}</td>
                <td className="bar-col">
                  <span className="mini-bar" style={{ width: `${(s.median / longest) * 100}%` }} aria-hidden="true" />
                  <span className="mono">{ms(s.median)}</span>
                </td>
                <td className="num mono">{ms(s.max)}</td>
                <td className={s.errors ? "num mono bad" : "num mono"}>
                  {s.errors || s.fallbacks ? `${s.errors ? `${s.errors} err` : ""}${s.errors && s.fallbacks ? ", " : ""}${s.fallbacks ? `${s.fallbacks} fb` : ""}` : "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
