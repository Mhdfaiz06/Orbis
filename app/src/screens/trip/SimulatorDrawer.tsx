// Simulation controls (only when the server has mode + sim and the mode is "sim"): virtual clock, injected events,
// and scripted scenarios polled every 2 s. Collapsed by default and clearly labelled.
import { useEffect, useState } from "react";
import { ApiError } from "@shared/runtimeApi";
import type { Itinerary, ScenarioRun, SimEvent } from "@shared/types";
import { runtime } from "../../services";
import { usePoll } from "../../shell/usePoll";
import { ErrorLine } from "../../ui/Feedback";
import { RUN_POLL_MS } from "./tripLogic";

const SCENARIO_TEXT: Record<string, string> = {
  rain_at_noon: "Rain at noon",
  landslide_closure: "Landslide closes a stop",
  lingerer_delay: "Someone lingers at a stop",
  traffic_jam: "Traffic jam",
};

const text = (e: unknown) => (e instanceof ApiError ? e.message : "The simulator did not answer.");

export default function SimulatorDrawer({ itinerary, onStep }: { itinerary: Itinerary; onStep: () => void }) {
  const [open, setOpen] = useState(false);
  const [clock, setClock] = useState("");
  const [scenarios, setScenarios] = useState<string[]>([]);
  const [scenario, setScenario] = useState("rain_at_noon");
  const [run, setRun] = useState<ScenarioRun | null>(null);
  const [paused, setPaused] = useState(false);
  const [active, setActive] = useState<number | null>(null);
  const [stop, setStop] = useState(itinerary.days[0]?.visits[0]?.poi_id ?? "");
  const [error, setError] = useState<string | null>(null);
  const stops = itinerary.days.flatMap((d) => d.visits.map((v) => ({ id: v.poi_id, label: `Day ${d.day}: ${v.name}`, date: d.date })));

  useEffect(() => {
    if (!open) return;
    runtime.simClock().then((c) => setClock(c.now.slice(0, 16))).catch((e: unknown) => setError(text(e)));
    runtime.listScenarios().then(setScenarios).catch((e: unknown) => setError(text(e)));
  }, [open]);

  usePoll(
    async () => {
      if (!run) return;
      const next = await runtime.getRun(run.run_id);
      setRun(next);
      setClock(next.now.slice(0, 16));
      onStep();
    },
    RUN_POLL_MS,
    open && !!run && !run.finished && !paused,
    run?.run_id ?? null,
  );

  async function act<T>(fn: () => Promise<T>, after?: (value: T) => void) {
    setError(null);
    try {
      const value = await fn();
      after?.(value);
      onStep();
    } catch (e) {
      setError(text(e));
    }
  }

  const dayDate = clock.slice(0, 10) || itinerary.days[0]?.date;
  const event = (e: SimEvent) => act(() => runtime.postSimEvent(e), (r) => setActive(r.active));

  return (
    <details className="card simulator" open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)} data-testid="simulator">
      <summary className="simulator-summary">
        <span className="badge badge-warn">Simulation</span> Simulator controls
      </summary>
      <div className="stack simulator-body">
        <div className="sim-row">
          <label className="field">
            <span>Virtual time</span>
            <input type="datetime-local" value={clock} onChange={(e) => setClock(e.target.value)} data-testid="sim-clock" />
          </label>
          <button type="button" className="button button-small" onClick={() => void act(() => runtime.setSimClock(`${clock}:00`))} disabled={!clock}>
            Set time
          </button>
        </div>

        <div>
          <p className="small muted">Inject an event {active !== null && `(${active} active)`}</p>
          <label className="field">
            <span>Place (for closure and crowd)</span>
            <select value={stop} onChange={(e) => setStop(e.target.value)}>
              {stops.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.label}
                </option>
              ))}
            </select>
          </label>
          <div className="chips sim-events">
            <button type="button" className="chip" onClick={() => void event({ type: "rain", date: dayDate, from: "11:00", to: "14:00" })} data-testid="sim-rain">
              Rain 11–14
            </button>
            <button
              type="button"
              className="chip"
              onClick={() => {
                const date = stops.find((s) => s.id === stop)?.date ?? dayDate;
                void event({ type: "closure", poi_id: stop, from: `${date}T00:00:00`, to: `${date}T23:59:00`, reason: "Closed (simulation)" });
              }}
              data-testid="sim-closure"
            >
              Close place
            </button>
            <button type="button" className="chip" onClick={() => void event({ type: "traffic", factor: 1.8, from: `${dayDate}T08:00:00`, to: `${dayDate}T20:00:00` })}>
              Traffic ×1.8
            </button>
            <button type="button" className="chip" onClick={() => void event({ type: "crowd", poi_id: stop, level: "high", from: `${dayDate}T10:00:00`, to: `${dayDate}T15:00:00` })}>
              Crowd
            </button>
            <button type="button" className="chip" onClick={() => void event({ type: "clear" })} data-testid="sim-clear">
              Clear all
            </button>
          </div>
        </div>

        <div className="sim-row">
          <label className="field">
            <span>Scenario</span>
            <select value={scenario} onChange={(e) => setScenario(e.target.value)} data-testid="sim-scenario">
              {(scenarios.length ? scenarios : Object.keys(SCENARIO_TEXT)).map((s) => (
                <option key={s} value={s}>
                  {SCENARIO_TEXT[s] ?? s}
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="button button-small button-primary"
            onClick={() => void act(() => runtime.startScenario(scenario, { itinerary_id: itinerary.itinerary_id, speed: 10 }), (r) => (setRun(r), setPaused(false)))}
            data-testid="sim-start"
          >
            Start
          </button>
        </div>

        {run && (
          <div className="sim-run small" data-testid="sim-run">
            <p>
              {run.finished ? "Finished" : paused ? "Paused" : "Running"} · virtual time <span className="mono">{run.now.slice(11, 16)}</span> · {run.events} events · {run.proposals} suggestions ·{" "}
              {run.accepted} applied · {run.declined} declined
            </p>
            {run.summary && (
              <p data-testid="sim-summary">
                {run.summary.stops_visited} stops visited, {run.summary.stops_left_that_day} left that day{run.summary.day_complete ? ", day complete" : ""}.
              </p>
            )}
            {!run.finished && (
              <div className="row-actions">
                {paused ? (
                  <button type="button" className="button button-small" onClick={() => void act(() => runtime.resumeRun(run.run_id), (r) => (setRun(r), setPaused(false)))}>
                    Resume
                  </button>
                ) : (
                  <button type="button" className="button button-small" onClick={() => void act(() => runtime.pauseRun(run.run_id), (r) => (setRun(r), setPaused(true)))}>
                    Pause
                  </button>
                )}
                <button type="button" className="button button-small" onClick={() => void act(() => runtime.stopRun(run.run_id), setRun)}>
                  Stop
                </button>
              </div>
            )}
          </div>
        )}
        <ErrorLine text={error} />
      </div>
    </details>
  );
}
