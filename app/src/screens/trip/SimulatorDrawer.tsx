// The simulator, controlled from the Trip screen (docs/webapp/2_DESIGN.md section 7). Shown only in Simulation mode
// when the server reports `sim` (or in the demo). It talks to the simulator service itself (simulatorApi.ts), so the
// simulator's own panel and this drawer change the same world. Collapsed by default ("Simulator · tap to open").
//   Clock: virtual time, 1x / 10x / 60x, Pause, jump to a time.
//   Make it happen: rain, traffic jam, close a place, busy crowd (small forms).
//   Scenarios: the simulator's four scripts, run on a trip day with this trip's stops.
//   Reset world, the last 10 actions, the monitor's last run, the simulator key, and a link to the full panel.
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ApiError } from "@shared/runtimeApi";
import {
  readSimKey,
  virtualNow,
  writeSimKey,
  type SimClockState,
  type SimCondition,
  type SimCrowdLevel,
  type SimScenario,
  type SimState,
  type SimulatorApi,
  type SimTravellerStop,
} from "@shared/simulatorApi";
import type { Itinerary, MonitorStatus } from "@shared/types";
import { runtime } from "../../services";
import { Icon } from "../../shell/icons";
import { usePoll } from "../../shell/usePoll";
import { ErrorLine } from "../../ui/Feedback";
import { ConfirmDialog } from "../../ui/Sheet";
import { RUN_POLL_MS } from "./tripLogic";

export const MONITOR_POLL_MS = 10_000;
const SPEEDS = [1, 10, 60];
const LOG_SIZE = 10;

const SCENARIO_TEXT: Record<string, string> = {
  rain_at_noon: "Rain at noon",
  landslide_closure: "Landslide closes a stop",
  lingerer_delay: "Someone lingers",
  traffic_jam: "Traffic jam",
};

type Tile = "rain" | "traffic" | "closure" | "crowd";
const TILES: { id: Tile; label: string; icon: string }[] = [
  { id: "rain", label: "Rain", icon: "rain" },
  { id: "traffic", label: "Traffic jam", icon: "traffic" },
  { id: "closure", label: "Close a place", icon: "closed" },
  { id: "crowd", label: "Busy crowd", icon: "crowd" },
];

const say = (e: unknown, fallback = "The simulator did not answer.") => (e instanceof ApiError ? e.message : fallback);

/** The trip day the simulated clock is on, else the first day. */
function tripDayFor(itinerary: Itinerary, date: string | undefined) {
  return itinerary.days.find((d) => d.date === date) ?? itinerary.days[0];
}

export function travellerStops(itinerary: Itinerary, day: number): SimTravellerStop[] {
  const d = itinerary.days.find((x) => x.day === day) ?? itinerary.days[0];
  return (d?.visits ?? []).map((v) => ({
    poi_id: v.poi_id,
    name: v.name,
    lat: v.lat,
    lon: v.lon,
    arrival: `${d.date}T${v.arrival.slice(0, 5)}:00`,
    departure: `${d.date}T${v.departure.slice(0, 5)}:00`,
  }));
}

function ago(seconds: number | null): string {
  if (seconds === null) return "has not run yet";
  if (seconds < 60) return `last ran ${seconds} s ago`;
  return `last ran ${Math.round(seconds / 60)} min ago`;
}

interface Props {
  itinerary: Itinerary;
  simulator: SimulatorApi;
  /** The simulator's clock after every read (the Trip screen's simulated time follows it). */
  onClock: (clock: SimClockState) => void;
  /** Something changed in the world: refresh proposals, notifications and conditions. */
  onStep: () => void;
}

export default function SimulatorDrawer({ itinerary, simulator, onClock, onStep }: Props) {
  const [open, setOpen] = useState(false);
  const [world, setWorld] = useState<SimState | null>(null);
  const [syncedAt, setSyncedAt] = useState(0);
  const [scenarios, setScenarios] = useState<SimScenario[]>([]);
  const [monitor, setMonitor] = useState<MonitorStatus | null>(null);
  const [tile, setTile] = useState<Tile | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string | null>>({});
  const [confirmReset, setConfirmReset] = useState(false);
  const [, redraw] = useState(0);

  const fail = (where: string, e: unknown) => setErrors((x) => ({ ...x, [where]: say(e) }));
  const clear = (where: string) => setErrors((x) => ({ ...x, [where]: null }));

  const take = useCallback(
    (state: SimState) => {
      setWorld(state);
      setSyncedAt(Date.now());
      onClock(state.clock);
    },
    [onClock],
  );

  const read = useCallback(async () => {
    try {
      take(await simulator.state());
      clear("world");
    } catch (e) {
      fail("world", e);
    }
  }, [simulator, take]);

  useEffect(() => {
    if (!open) return;
    void read();
    simulator.scenarios().then(setScenarios).catch((e: unknown) => fail("scenarios", e));
  }, [open, simulator, read]);

  usePoll(read, RUN_POLL_MS, open);
  usePoll(
    async () => setMonitor(await runtime.getMonitorStatus()),
    MONITOR_POLL_MS,
    open,
  );

  // the big clock runs between reads
  const running = open && !!world && !world.clock.paused;
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => redraw((n) => n + 1), 1000);
    return () => window.clearInterval(timer);
  }, [running]);

  /** Run one control call; the answer is the new world. Errors show under the control that failed. */
  async function act(where: string, fn: () => Promise<SimState>, after?: () => void) {
    setBusy(where);
    clear(where);
    try {
      take(await fn());
      after?.();
      onStep();
    } catch (e) {
      fail(where, e);
    } finally {
      setBusy(null);
    }
  }

  const now = world ? virtualNow(world.clock, syncedAt, Date.now()) : null;
  const day = tripDayFor(itinerary, now?.slice(0, 10));
  const dates = itinerary.days.map((d) => ({ value: d.date, label: `Day ${d.day} · ${d.date}` }));
  const places = itinerary.days.flatMap((d) => d.visits.map((v) => ({ id: v.poi_id, label: `Day ${d.day}: ${v.name}`, date: d.date })));
  const followed = world?.travellers.some((t) => t.itinerary_id === itinerary.itinerary_id) ?? false;

  async function startScenario(name: string) {
    // Scenarios happen on the simulator's current date: put the clock on a trip day first, and have the simulated
    // traveller follow this trip's stops (a scenario's traveller step keeps them).
    await act(`scenario-${name}`, async () => {
      await simulator.setClock({ now: `${day.date}T07:30:00` });
      await simulator.traveller({ itinerary_id: itinerary.itinerary_id, style: "punctual", stops: travellerStops(itinerary, day.day) });
      return simulator.scenario(name, { itinerary_id: itinerary.itinerary_id });
    });
  }

  const log = (world?.log ?? []).slice(-LOG_SIZE).reverse();

  return (
    <section className={`card simulator${open ? " is-open" : ""}`} data-testid="simulator">
      <button type="button" className="sim-handle" aria-expanded={open} onClick={() => setOpen((o) => !o)} data-testid="sim-handle">
        <Icon name="flask" />
        <span>{open ? "Simulator" : "Simulator · tap to open"}</span>
      </button>

      {open && (
        <div className="stack simulator-body">
          <ErrorLine text={errors.world ?? null} testId="sim-error" />

          {/* Clock */}
          <div className="sim-clock" data-testid="sim-clock">
            <Icon name="clock" size={20} />
            <div>
              <p className="sim-clock-time tabular" data-testid="sim-clock-now">
                {now ? now.slice(11, 16) : "--:--"}
              </p>
              <p className="small muted tabular">
                {now ? now.slice(0, 10) : ""} {world ? (world.clock.paused ? "· paused" : `· ${world.clock.speed}x`) : ""}
              </p>
            </div>
          </div>
          <div className="chips" role="group" aria-label="Clock speed">
            {SPEEDS.map((s) => (
              <button
                key={s}
                type="button"
                className={`chip${world && !world.clock.paused && world.clock.speed === s ? " is-selected" : ""}`}
                aria-pressed={!!world && !world.clock.paused && world.clock.speed === s}
                disabled={busy === "clock"}
                onClick={() => void act("clock", () => simulator.setClock({ speed: s, paused: false }))}
                data-testid={`sim-speed-${s}`}
              >
                {s}x
              </button>
            ))}
            <button
              type="button"
              className={`chip${world?.clock.paused ? " is-selected" : ""}`}
              aria-pressed={!!world?.clock.paused}
              disabled={busy === "clock"}
              onClick={() => void act("clock", () => simulator.setClock({ paused: !world?.clock.paused }))}
              data-testid="sim-pause"
            >
              {world?.clock.paused ? "Resume" : "Pause"}
            </button>
          </div>
          <JumpForm defaultValue={`${day.date}T09:00`} busy={busy === "clock"} onJump={(value) => void act("clock", () => simulator.setClock({ now: `${value}:00` }))} />
          <ErrorLine text={errors.clock ?? null} />

          {/* Make it happen */}
          <h3 className="sim-heading">Make it happen</h3>
          <div className="sim-tiles">
            {TILES.map((t) => (
              <button
                key={t.id}
                type="button"
                className={`sim-tile${tile === t.id ? " is-selected" : ""}`}
                aria-expanded={tile === t.id}
                onClick={() => setTile((x) => (x === t.id ? null : t.id))}
                data-testid={`sim-tile-${t.id}`}
              >
                <Icon name={t.icon} size={22} />
                <span>{t.label}</span>
              </button>
            ))}
          </div>
          {tile === "rain" && (
            <RainForm
              dates={dates}
              day={day.date}
              busy={busy === "rain"}
              onSubmit={(b) => void act("rain", () => simulator.weather(b), () => setTile(null))}
            />
          )}
          {tile === "traffic" && (
            <TrafficForm dates={dates} day={day.date} busy={busy === "traffic"} onSubmit={(b) => void act("traffic", () => simulator.traffic(b), () => setTile(null))} />
          )}
          {tile === "closure" && (
            <ClosureForm places={places} busy={busy === "closure"} onSubmit={(b) => void act("closure", () => simulator.closure(b), () => setTile(null))} />
          )}
          {tile === "crowd" && (
            <CrowdForm places={places} busy={busy === "crowd"} onSubmit={(b) => void act("crowd", () => simulator.crowd(b), () => setTile(null))} />
          )}
          {tile && <ErrorLine text={errors[tile] ?? null} testId="sim-tile-error" />}

          {/* Scenarios */}
          <h3 className="sim-heading">Scenarios</h3>
          <p className="small muted">Runs on day {day.day} ({day.date}) with this trip's stops. Use the clock to pause or speed it up.</p>
          <ul className="sim-scenarios plain-list">
            {(scenarios.length ? scenarios : Object.keys(SCENARIO_TEXT).map((name) => ({ name, description: "" }))).map((s) => (
              <li key={s.name} className="sim-scenario" data-testid={`sim-scenario-${s.name}`}>
                <div>
                  <p className="sim-scenario-name">{SCENARIO_TEXT[s.name] ?? s.name}</p>
                  {s.description && <p className="small muted">{s.description}</p>}
                  <ErrorLine text={errors[`scenario-${s.name}`] ?? null} />
                </div>
                <button
                  type="button"
                  className="button button-small"
                  disabled={busy !== null}
                  onClick={() => void startScenario(s.name)}
                  data-testid={`sim-start-${s.name}`}
                >
                  {busy === `scenario-${s.name}` ? "Starting…" : "Start"}
                </button>
              </li>
            ))}
          </ul>
          <ScenarioProgress now={now} date={day.date} />

          {/* Traveller, reset, monitor, log */}
          <div className="sim-row-actions">
            {!followed && (
              <button
                type="button"
                className="button button-small"
                disabled={busy !== null}
                onClick={() => void act("traveller", () => simulator.traveller({ itinerary_id: itinerary.itinerary_id, style: "punctual", stops: travellerStops(itinerary, day.day) }))}
                data-testid="sim-follow"
              >
                Follow this trip
              </button>
            )}
            <button type="button" className="button button-small button-text" onClick={() => setConfirmReset(true)} data-testid="sim-reset">
              Reset world
            </button>
          </div>
          <ErrorLine text={errors.traveller ?? errors.reset ?? null} />

          <p className="small muted" data-testid="sim-monitor">
            {monitor ? `Monitor ${monitor.running ? ago(monitor.seconds_since_last_tick) : "is not running"}${monitor.last_error ? ` · ${monitor.last_error}` : ""}` : "Monitor status…"}
          </p>

          <div>
            <h3 className="sim-heading">Log</h3>
            {log.length === 0 ? (
              <p className="small muted">Nothing yet.</p>
            ) : (
              <ol className="sim-log plain-list" data-testid="sim-log">
                {log.map((entry, i) => (
                  <li key={`${entry.real_at}-${i}`} className="small">
                    <span className="mono tabular">{entry.virtual_at.slice(11, 16)}</span> {entry.message}
                  </li>
                ))}
              </ol>
            )}
          </div>

          <SimKey onSaved={() => void read()} />
          {simulator.baseUrl && (
            <a className="sim-panel-link small" href={`${simulator.baseUrl}/`} target="_blank" rel="noopener noreferrer" data-testid="sim-panel-link">
              Open full simulator panel <Icon name="external" size={16} />
            </a>
          )}
        </div>
      )}

      {confirmReset && (
        <ConfirmDialog
          title="Reset the simulated world?"
          body="Weather, traffic, closures, crowds and travellers are cleared and the clock starts again. Your trip is not changed."
          confirmLabel="Reset world"
          testId="sim-reset-dialog"
          danger
          onCancel={() => setConfirmReset(false)}
          onConfirm={() => {
            setConfirmReset(false);
            void act("reset", () => simulator.reset());
          }}
        />
      )}
    </section>
  );
}

function JumpForm({ defaultValue, busy, onJump }: { defaultValue: string; busy: boolean; onJump: (value: string) => void }) {
  const [value, setValue] = useState(defaultValue);
  return (
    <form
      className="sim-row"
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        if (value) onJump(value);
      }}
    >
      <label className="field">
        <span>Jump to</span>
        <input type="datetime-local" value={value} onChange={(e) => setValue(e.target.value)} data-testid="sim-jump-input" />
      </label>
      <button type="submit" className="button button-small" disabled={busy || !value} data-testid="sim-jump">
        Go
      </button>
    </form>
  );
}

type Option = { value: string; label: string };

function RainForm({ dates, day, busy, onSubmit }: { dates: Option[]; day: string; busy: boolean; onSubmit: (b: { date: string; from: string; to: string; condition: SimCondition }) => void }) {
  const [date, setDate] = useState(day);
  const [from, setFrom] = useState("11:00");
  const [to, setTo] = useState("14:00");
  const [condition, setCondition] = useState<SimCondition>("rain");
  return (
    <form className="sim-form" onSubmit={(e) => (e.preventDefault(), onSubmit({ date, from, to, condition }))} data-testid="sim-rain-form">
      <DateSelect dates={dates} value={date} onChange={setDate} />
      <TimeRange from={from} to={to} setFrom={setFrom} setTo={setTo} />
      <label className="field">
        <span>How heavy</span>
        <select value={condition} onChange={(e) => setCondition(e.target.value as SimCondition)}>
          <option value="rain">Rain</option>
          <option value="heavy_rain">Heavy rain</option>
          <option value="storm">Storm</option>
        </select>
      </label>
      <button type="submit" className="button button-small button-primary" disabled={busy || to <= from} data-testid="sim-rain-add">
        Add rain
      </button>
    </form>
  );
}

function TrafficForm({ dates, day, busy, onSubmit }: { dates: Option[]; day: string; busy: boolean; onSubmit: (b: { from: string; to: string; factor: number }) => void }) {
  const [date, setDate] = useState(day);
  const [from, setFrom] = useState("08:00");
  const [to, setTo] = useState("20:00");
  const [factor, setFactor] = useState(1.8);
  return (
    <form className="sim-form" onSubmit={(e) => (e.preventDefault(), onSubmit({ from: `${date}T${from}`, to: `${date}T${to}`, factor }))} data-testid="sim-traffic-form">
      <DateSelect dates={dates} value={date} onChange={setDate} />
      <TimeRange from={from} to={to} setFrom={setFrom} setTo={setTo} />
      <label className="field">
        <span>
          Drives take <strong className="tabular">{Math.round((factor - 1) * 100)}%</strong> longer
        </span>
        <input type="range" min={1.1} max={3} step={0.1} value={factor} onChange={(e) => setFactor(Number(e.target.value))} data-testid="sim-traffic-factor" />
      </label>
      <button type="submit" className="button button-small button-primary" disabled={busy || to <= from} data-testid="sim-traffic-add">
        Add traffic jam
      </button>
    </form>
  );
}

type Place = { id: string; label: string; date: string };

function ClosureForm({ places, busy, onSubmit }: { places: Place[]; busy: boolean; onSubmit: (b: { poi_id: string; from: string; to: string; reason: string }) => void }) {
  const [poi, setPoi] = useState(places[0]?.id ?? "");
  const [reason, setReason] = useState("Landslide");
  const date = places.find((p) => p.id === poi)?.date ?? "";
  return (
    <form className="sim-form" onSubmit={(e) => (e.preventDefault(), onSubmit({ poi_id: poi, from: `${date}T00:00`, to: `${date}T23:59`, reason }))} data-testid="sim-closure-form">
      <PlaceSelect places={places} value={poi} onChange={setPoi} />
      <label className="field">
        <span>Why (shown to the traveller)</span>
        <input value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
      </label>
      <p className="small muted">Closed all day on {date}.</p>
      <button type="submit" className="button button-small button-primary" disabled={busy || !poi} data-testid="sim-closure-add">
        Close this place
      </button>
    </form>
  );
}

function CrowdForm({ places, busy, onSubmit }: { places: Place[]; busy: boolean; onSubmit: (b: { poi_id: string; from: string; to: string; level: SimCrowdLevel }) => void }) {
  const [poi, setPoi] = useState(places[0]?.id ?? "");
  const [from, setFrom] = useState("10:00");
  const [to, setTo] = useState("15:00");
  const [level, setLevel] = useState<SimCrowdLevel>("high");
  const date = places.find((p) => p.id === poi)?.date ?? "";
  return (
    <form className="sim-form" onSubmit={(e) => (e.preventDefault(), onSubmit({ poi_id: poi, from: `${date}T${from}`, to: `${date}T${to}`, level }))} data-testid="sim-crowd-form">
      <PlaceSelect places={places} value={poi} onChange={setPoi} />
      <TimeRange from={from} to={to} setFrom={setFrom} setTo={setTo} />
      <label className="field">
        <span>How busy</span>
        <select value={level} onChange={(e) => setLevel(e.target.value as SimCrowdLevel)}>
          <option value="medium">Busy</option>
          <option value="high">Very busy</option>
          <option value="low">Quiet</option>
        </select>
      </label>
      <button type="submit" className="button button-small button-primary" disabled={busy || !poi || to <= from} data-testid="sim-crowd-add">
        Add crowd
      </button>
    </form>
  );
}

function DateSelect({ dates, value, onChange }: { dates: Option[]; value: string; onChange: (v: string) => void }) {
  return (
    <label className="field">
      <span>Day</span>
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {dates.map((d) => (
          <option key={d.value} value={d.value}>
            {d.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function PlaceSelect({ places, value, onChange }: { places: Place[]; value: string; onChange: (v: string) => void }) {
  return (
    <label className="field">
      <span>Place</span>
      <select value={value} onChange={(e) => onChange(e.target.value)} data-testid="sim-place">
        {places.map((p) => (
          <option key={p.id} value={p.id}>
            {p.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function TimeRange({ from, to, setFrom, setTo }: { from: string; to: string; setFrom: (v: string) => void; setTo: (v: string) => void }) {
  return (
    <div className="sim-row">
      <label className="field">
        <span>From</span>
        <input type="time" value={from} onChange={(e) => setFrom(e.target.value)} />
      </label>
      <label className="field">
        <span>To</span>
        <input type="time" value={to} onChange={(e) => setTo(e.target.value)} />
      </label>
    </div>
  );
}

/** A thin line across the scenario day (08:00 to 20:00) showing how far the simulated clock is. */
function ScenarioProgress({ now, date }: { now: string | null; date: string }) {
  if (!now || now.slice(0, 10) !== date) return null;
  const minutes = Number(now.slice(11, 13)) * 60 + Number(now.slice(14, 16));
  const share = Math.min(1, Math.max(0, (minutes - 8 * 60) / (12 * 60)));
  return (
    <div className="sim-progress" role="progressbar" aria-label="Scenario day" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(share * 100)} data-testid="sim-progress">
      <span style={{ transform: `scaleX(${share})` }} />
    </div>
  );
}

/** The simulator key (SIM_CONTROL_TOKEN on the simulator), kept on this device only. */
function SimKey({ onSaved }: { onSaved: () => void }) {
  const [value, setValue] = useState(readSimKey());
  const [saved, setSaved] = useState(false);
  return (
    <details className="sim-key small">
      <summary>Simulator key</summary>
      <form
        className="sim-row"
        onSubmit={(e) => {
          e.preventDefault();
          writeSimKey(value);
          setSaved(true);
          onSaved();
        }}
      >
        <label className="field">
          <span>Needed only when the simulator is protected. Kept on this device.</span>
          <input type="password" autoComplete="off" value={value} onChange={(e) => (setValue(e.target.value), setSaved(false))} data-testid="sim-key" />
        </label>
        <button type="submit" className="button button-small" data-testid="sim-key-save">
          {saved ? "Saved" : "Save"}
        </button>
      </form>
    </details>
  );
}
