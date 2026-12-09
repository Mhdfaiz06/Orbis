import { useMemo } from "react";
import { isError, isFallback, ms, stageLabel, startMs, usedProvider, type Provider, type Span } from "./model";

// Pipeline order: a request flows left to right through these.
const ORDER = ["places", "ranking", "scheduler", "routing", "traffic", "weather", "store", "monitor"];

interface Usage {
  calls: number;
  median: number | null;
  errors: number;
  fallbacks: number;
  last: string | null;
}

function usage(provider: Provider, spans: Span[]): Usage {
  const mine = spans.filter((s) => provider.stages.includes(s.stage)).sort((a, b) => startMs(b) - startMs(a));
  const d = mine.map((s) => s.duration_ms).sort((a, b) => a - b);
  const last = mine.map(usedProvider).find((v) => v) ?? null;
  return {
    calls: mine.length,
    median: d.length ? d[Math.floor((d.length - 1) / 2)] : null,
    errors: mine.filter(isError).length,
    fallbacks: mine.filter(isFallback).length,
    last,
  };
}

export function ProviderMap({
  providers,
  spans,
  selected,
  highlighted,
  onSelect,
}: {
  providers: Provider[];
  spans: Span[];
  selected: string | null;
  highlighted: Set<string>;
  onSelect: (id: string | null) => void;
}) {
  const ordered = useMemo(
    () => [...providers].sort((a, b) => ORDER.indexOf(a.id) - ORDER.indexOf(b.id)),
    [providers],
  );
  const stats = useMemo(() => new Map(ordered.map((p) => [p.id, usage(p, spans)])), [ordered, spans]);

  return (
    <ol className="provider-map" aria-label="Providers in pipeline order">
      {ordered.map((p) => {
        const u = stats.get(p.id)!;
        const classes = ["provider"];
        if (selected === p.id) classes.push("on");
        if (highlighted.has(p.id)) classes.push("used");
        if (p.status !== "ok") classes.push(`is-${p.status}`);
        return (
          <li key={p.id} className="provider-slot">
            <button
              type="button"
              className={classes.join(" ")}
              aria-pressed={selected === p.id}
              aria-label={`${p.label}: ${p.mode.current}`}
              onClick={() => onSelect(selected === p.id ? null : p.id)}
            >
              <span className="provider-head">
                <span className={`state is-${p.status}`} aria-hidden="true" />
                <span className="provider-name">{p.label}</span>
              </span>
              <span className={p.mode.current.length > 11 ? "provider-mode long" : "provider-mode"}>{p.mode.current}</span>
              <span className="provider-line">
                {p.fallback ? `fallback ${p.fallback.current}` : "no fallback"}
              </span>
              <span className="provider-line">
                {u.calls ? `${u.calls} span${u.calls === 1 ? "" : "s"} · ${ms(u.median ?? 0)}` : "not used yet"}
              </span>
              {u.last && <span className="provider-line">last used <span className="mono">{u.last}</span></span>}
              {(u.errors > 0 || u.fallbacks > 0) && (
                <span className="provider-flags">
                  {u.errors > 0 && <span className="flag is-error">{u.errors} error{u.errors === 1 ? "" : "s"}</span>}
                  {u.fallbacks > 0 && <span className="flag is-fallback">{u.fallbacks} fallback</span>}
                </span>
              )}
            </button>
          </li>
        );
      })}
    </ol>
  );
}

export function ProviderDetail({
  provider,
  switching,
  onStage,
  onClose,
}: {
  provider: Provider;
  switching: string;
  onStage: (stage: string) => void;
  onClose: () => void;
}) {
  const details = Object.entries(provider.details);

  return (
    <section className="pl-card provider-detail" aria-label={`${provider.label} provider`}>
      <div className="pl-card-head">
        <h3>{provider.label}</h3>
        <button type="button" className="link" onClick={onClose}>
          Close
        </button>
      </div>
      <p className="small">{provider.role}</p>
      {provider.note && <p className={provider.status === "ok" ? "small muted" : "small warn-text"}>{provider.note}</p>}

      <div className="choice-grid">
        <Choice title="Provider" choice={provider.mode} />
        {provider.fallback && <Choice title="Fallback" choice={provider.fallback} />}
      </div>

      {details.length > 0 && (
        <dl className="facts">
          {details.map(([k, v]) => (
            <div key={k}>
              <dt>{k.replace(/_/g, " ")}</dt>
              <dd className="mono">{String(v)}</dd>
            </div>
          ))}
        </dl>
      )}

      <p className="small label">Stages it powers</p>
      <div className="stage-chips">
        {provider.stages.map((s) => (
          <button key={s} type="button" className="chip" onClick={() => onStage(s)} title={`Show requests that ran ${s}`}>
            {stageLabel(s)} <span className="mono">{s}</span>
          </button>
        ))}
      </div>

      <p className="small muted switch-note">
        {switching === "restart" && provider.mode.env && provider.mode.options.length > 1
          ? `To switch: set ${provider.mode.env} to one of ${provider.mode.options.join(", ")} in .env and restart the backend. Switching from this page is not built yet.`
          : "Not switchable."}
      </p>
    </section>
  );
}

function Choice({ title, choice }: { title: string; choice: { env: string | null; current: string; options: string[]; automatic?: boolean } }) {
  return (
    <div className="choice">
      <p className="small label">
        {title}
        {choice.env && <span className="mono"> {choice.env}</span>}
        {choice.automatic && <span> (automatic)</span>}
      </p>
      <ul className="options" aria-label={`${title} options`}>
        {(choice.options.length ? choice.options : [choice.current]).map((o) => (
          <li key={o} className={o === choice.current ? "option on" : "option"} aria-current={o === choice.current}>
            {o}
          </li>
        ))}
      </ul>
    </div>
  );
}
