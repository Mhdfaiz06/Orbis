// 5.5 More: My trips (5.6), install, permissions centre, mode switch, insights, server facts, console link.
import { useHome } from "../../home/HomeContext";
import { useEffect, useState } from "react";
import { API_URL } from "@shared/api";
import type { ResolvedCapabilities } from "@shared/capabilities";
import { FEATURES } from "@shared/mockRuntime";
import { ApiError } from "@shared/runtimeApi";
import type { Health, LearningSummary, PlacesBudget, Results } from "@shared/types";
import { isIos, promptInstall, useInstallState } from "../../pwa/install";
import { PUSH_NOT_SET_UP, isSubscribed, pushSupported, subscribeToPush } from "../../pwa/push";
import { serviceWorkerSupported } from "../../pwa/register";
import { wakeLockSupported } from "../../pwa/wakeLock";
import { PERMISSION_TEXT, locationPermission, notificationPermission, requestLocation, requestNotifications, type PermissionView } from "../../pwa/permissions";
import { runtime } from "../../services";
import { ModeToggle } from "../../shell/ModeToggle";
import { applyTheme, savedTheme, type Theme } from "../../shell/theme";
import { useModeContext } from "../../state/ModeContext";
import { Skeleton } from "../../ui/Brand";
import { useTrip } from "../../state/TripContext";
import type { TripEntry } from "../../state/myTrips";
import { ConfirmDialog } from "../../ui/Sheet";

interface Props {
  capabilities: ResolvedCapabilities;
  loading: boolean;
  mock: boolean;
  onOpenTrip: () => void;
}

const SOURCE_TEXT: Record<ResolvedCapabilities["source"], string> = {
  mock: "Demo data (?mock=1): every feature is on.",
  server: "Reported by the server.",
  fallback: "The server did not say, so only the basic features are shown.",
};

export default function MoreScreen({ capabilities, loading, mock, onOpenTrip }: Props) {
  const home = useHome();
  const features = capabilities.capabilities.features;
  return (
    <div className="more stack">
      <h1 className={home ? "sr-only" : "screen-title"}>Profile</h1>
      <MyTrips onOpenTrip={onOpenTrip} />
      <h2 className="profile-group">Settings</h2>
      {features.mode && <ModeCard />}
      <Appearance />
      <Permissions push={features.push} />
      <h2 className="profile-group">This app</h2>
      <Install />
      {features.navigation && <NavigationLimits />}
      <section className="card how-card" data-testid="how-card">
        <h2 className="card-title">How Orbis works</h2>
        <p className="small">Three short cards: what you tell Orbis, how the plan is made, and how changes are suggested.</p>
        <a className="button" href="#/how" data-testid="open-how">
          See how it works
        </a>
      </section>
      {features.results && <Insights />}
      {features.learning && <Learning />}
      <ServerInfo capabilities={capabilities} loading={loading} mock={mock} />
    </div>
  );
}

function shortDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

function MyTrips({ onOpenTrip }: { onOpenTrip: () => void }) {
  const trip = useTrip();
  const [removing, setRemoving] = useState<TripEntry | null>(null);

  return (
    <section className="card" data-testid="my-trips">
      <h2 className="card-title">My trips</h2>
      {trip.trips.length === 0 && <p className="small muted">Trips you plan or join on this device are listed here.</p>}
      <ul className="plain-list">
        {trip.trips.map((t) => {
          const open = trip.openId === t.itinerary_id && trip.status === "ready";
          return (
            <li key={t.itinerary_id} className="my-trip" data-testid="my-trip">
              <div>
                <p className="my-trip-title">{t.title}</p>
                <p className="small muted">
                  {t.kind === "group" ? `Group trip ${t.trip_code ?? ""}` : "Just me"} · saved {shortDate(t.created_at)}
                  {open && " · open now"}
                </p>
              </div>
              <div className="row-actions">
                <button
                  type="button"
                  className="button button-small"
                  onClick={async () => {
                    await trip.open(t.itinerary_id);
                    onOpenTrip();
                  }}
                  data-testid="open-trip"
                >
                  Open
                </button>
                <button type="button" className="button button-small" onClick={() => setRemoving(t)} data-testid="remove-trip">
                  Remove
                </button>
              </div>
            </li>
          );
        })}
      </ul>
      {removing && (
        <ConfirmDialog
          title="Remove from My trips?"
          body={`${removing.title} is removed from this device’s list only. It stays on the server, and anyone you shared it with keeps it.`}
          confirmLabel="Remove"
          danger
          testId="remove-trip-dialog"
          onCancel={() => setRemoving(null)}
          onConfirm={() => {
            trip.forget(removing.itinerary_id);
            setRemoving(null);
          }}
        />
      )}
    </section>
  );
}

function Install() {
  const state = useInstallState();
  const [result, setResult] = useState<string | null>(null);
  if (state === "installed") return null;

  return (
    <section className="card" data-testid="install">
      <h2 className="card-title">Install Orbis</h2>
      {state === "can_prompt" && (
        <>
          <p className="small">Add Orbis to your home screen. It opens like an app and keeps your trip handy.</p>
          <button
            type="button"
            className="button button-primary"
            onClick={async () => setResult((await promptInstall()) === "accepted" ? "Installing…" : "Not installed. You can install it later from here.")}
            data-testid="install-button"
          >
            Install Orbis
          </button>
        </>
      )}
      {state === "ios" && (
        <ol className="small steps" data-testid="install-ios">
          <li>Open this page in Safari.</li>
          <li>Tap the Share button.</li>
          <li>Choose “Add to Home Screen”.</li>
        </ol>
      )}
      {state === "manual" && <p className="small muted">Open your browser’s menu and choose “Install app” or “Add to Home screen”. On a phone this works best over HTTPS.</p>}
      {result && <p className="small">{result}</p>}
    </section>
  );
}

function Permissions({ push }: { push: boolean }) {
  const [location, setLocation] = useState<PermissionView>("unknown");
  const [notify, setNotify] = useState<PermissionView>(() => notificationPermission());
  const [pushNote, setPushNote] = useState<string | null>(null);
  const [pushReady, setPushReady] = useState(false);
  const [subscribed, setSubscribed] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void locationPermission().then(setLocation);
  }, []);

  useEffect(() => {
    if (!push) return;
    if (!pushSupported()) {
      setPushNote("This browser cannot receive push notifications. Reminders still show on the Trip screen.");
      return;
    }
    void isSubscribed().then(setSubscribed);
    runtime
      .getPushKey()
      .then(() => setPushReady(true))
      .catch((e: unknown) => {
        // 503 means push is not set up on this server: say so, it is not an error.
        setPushNote(e instanceof ApiError && e.status === 503 ? PUSH_NOT_SET_UP : "Push notifications are not available right now.");
      });
  }, [push]);

  // Asks for permission (only from this button), then subscribes this browser.
  const turnOnPush = async () => {
    setBusy(true);
    const permission = notify === "granted" ? notify : await requestNotifications();
    setNotify(permission);
    if (permission === "granted") {
      const outcome = await subscribeToPush(runtime);
      setSubscribed(outcome.ok);
      setPushNote(outcome.ok ? null : outcome.message);
    }
    setBusy(false);
  };

  return (
    <section className="card" data-testid="permissions">
      <h2 className="card-title">Permissions</h2>
      <div className="permission" data-testid="permission-location">
        <div>
          <p className="permission-name">
            Location <span className="badge">{PERMISSION_TEXT[location]}</span>
          </p>
          <p className="small muted">Used only while the Trip screen is open, to tell how late you are and to point Maps the right way.</p>
        </div>
        {location !== "granted" && location !== "unsupported" && (
          <button type="button" className="button button-small" onClick={async () => setLocation(await requestLocation())} data-testid="ask-location">
            Allow
          </button>
        )}
      </div>
      {push && (
        <div className="permission" data-testid="permission-notifications">
          <div>
            <p className="permission-name">
              Notifications <span className="badge">{subscribed && notify === "granted" ? "On" : PERMISSION_TEXT[notify]}</span>
            </p>
            <p className="small muted">
              For “time to leave” reminders and changes to your trip.{isIos() ? " On iPhone this needs the installed app (iOS 16.4 or later)." : ""}
            </p>
            {pushNote && (
              <p className="small" data-testid="push-note">
                {pushNote}
              </p>
            )}
          </div>
          {pushReady && !subscribed && (notify === "prompt" || notify === "granted") && (
            <button type="button" className="button button-small" disabled={busy} onClick={() => void turnOnPush()} data-testid="ask-notifications">
              {notify === "granted" ? "Turn on" : "Allow"}
            </button>
          )}
        </div>
      )}
      <div className="permission" data-testid="permission-screen">
        <div>
          <p className="permission-name">
            Keep screen on <span className="badge">{wakeLockSupported() ? "Supported" : PERMISSION_TEXT.unsupported}</span>
          </p>
          <p className="small muted">
            {wakeLockSupported()
              ? "While you share your location on the Trip screen, the screen stays on. No permission is needed."
              : "This browser cannot keep the screen on; your phone may lock while you travel."}
          </p>
        </div>
      </div>
      <div className="permission" data-testid="permission-offline">
        <div>
          <p className="permission-name">
            Offline start <span className="badge">{serviceWorkerSupported() ? "Supported" : PERMISSION_TEXT.unsupported}</span>
          </p>
          <p className="small muted">
            {serviceWorkerSupported()
              ? "After the first visit the app opens without a connection; trip data still needs the server."
              : "This browser cannot keep the app for offline use."}
          </p>
        </div>
      </div>
      {notify === "denied" && <p className="small muted">Blocked permissions can be changed in the browser’s site settings.</p>}
    </section>
  );
}

/** app/design.md 1.5: light (cream page, beige cards) or dark (navy-deep page, navy cards, cream text). */
function Appearance() {
  const [theme, setTheme] = useState<Theme>(savedTheme);
  const choose = (t: Theme) => {
    applyTheme(t);
    setTheme(t);
  };
  return (
    <section className="card" data-testid="appearance">
      <h2 className="card-title">Appearance</h2>
      <div className="chips" role="group" aria-label="Theme">
        {(["light", "dark"] as const).map((t) => (
          <button key={t} type="button" className="chip" aria-pressed={theme === t} onClick={() => choose(t)} data-testid={`theme-${t}`}>
            {t === "light" ? "Light" : "Dark"}
          </button>
        ))}
      </div>
      <p className="small muted">Dark keeps the map light for now; the sheet, the dock and the cards turn navy.</p>
    </section>
  );
}

function ModeCard() {
  const { mode, state } = useModeContext();
  const address = state?.sim_public_url || state?.sim_url || "";
  const status = state?.sim_reachable === true ? "answering" : state?.sim_reachable === false ? "not reachable" : "checked when you switch to Simulation";
  return (
    <section className="card mode-card" data-testid="mode">
      <h2 className="card-title">Mode</h2>
      <p className="small">
        Now: <strong data-testid="mode-now">{mode === "sim" ? "Simulation" : mode === "live" ? "Live" : "…"}</strong>
      </p>
      <ModeToggle large />
      <ul className="plain-list small mode-explain">
        <li>
          <strong>Live:</strong> real time, live weather and your phone’s position.
        </li>
        <li>
          <strong>Simulation:</strong> time, weather, traffic and the traveller come from the simulator, so you can try rain or a closure.
        </li>
      </ul>
      {address && (
        <p className="small muted" data-testid="sim-address">
          Simulator: <span className="mono">{address}</span> ({status})
        </p>
      )}
    </section>
  );
}

/** GET /api/learning/summary: what the learning engine has seen (capability `learning`). */
function Learning() {
  const [summary, setSummary] = useState<LearningSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    runtime
      .getLearningSummary()
      .then(setSummary)
      .catch((e: unknown) => setError(e instanceof ApiError ? e.message : "Learning is not available."));
  }, []);
  return (
    <section className="card" data-testid="learning">
      <h2 className="card-title">Learning</h2>
      <p className="small muted">What Orbis has learned from trips so far: drive times, busy hours and which changes people accept.</p>
      {error && <p className="error-line">{error}</p>}
      {!summary && !error && <Skeleton label="Loading what Orbis has learned" lines={2} />}
      {summary && (
        <div className="stat-tiles">
          <StatTile label="Trips seen" value={String(summary.trips)} />
          <StatTile label="Events" value={String(summary.events)} />
          <StatTile label="From simulation" value={`${Math.round(summary.simulated_share * 100)}%`} />
        </div>
      )}
      {summary && <p className="small muted">{lastRunText(summary.last_run)}</p>}
    </section>
  );
}

function StatTile({ label, value }: { label: string; value: string }) {
  return (
    <div className="stat-tile">
      <p className="stat-value tabular">{value}</p>
      <p className="stat-label small">{label}</p>
    </div>
  );
}

type Flat = Record<string, number | string | boolean | null>;

const isFlat = (v: unknown): v is Flat =>
  !!v && typeof v === "object" && !Array.isArray(v) && Object.values(v as object).every((x) => x === null || typeof x !== "object");

const label = (key: string) => key.replace(/_pct$/, "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
const shown = (key: string, value: number) => (key.endsWith("_pct") ? `${value.toLocaleString("en-IN", { maximumFractionDigits: 1 })}%` : value.toLocaleString("en-IN", { maximumFractionDigits: 3 }));

/** GET /api/results (docs/API_V2.md section 7): headline numbers as tiles, one bar chart, flat sections as tables.
 * Nested sections and lists (for example the trial-by-trial rows) are left to evaluation/results.md. */
function Insights() {
  const [results, setResults] = useState<Results | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    runtime
      .getResults()
      .then(setResults)
      .catch((e: unknown) => setError(e instanceof ApiError ? e.message : "Results are not available."));
  }, []);

  const entries = results ? Object.entries(results) : [];
  const flatSections = entries.filter(([k, v]) => k !== "headlines" && isFlat(v)) as [string, Flat][];
  const headlines = results && isFlat(results.headlines) ? (results.headlines as Flat) : flatSections[0]?.[1] ?? null;
  const numbers = headlines ? (Object.entries(headlines).filter(([, v]) => typeof v === "number") as [string, number][]) : [];
  const percents = numbers.filter(([k]) => k.endsWith("_pct"));
  const facts = entries.filter(([, v]) => v === null || typeof v !== "object").filter(([k]) => !["placeholder", "note"].includes(k));
  const skipped = entries.filter(([k, v]) => v !== null && typeof v === "object" && k !== "headlines" && !isFlat(v)).map(([k]) => k);

  return (
    <section className="card" data-testid="insights">
      <h2 className="card-title">Insights</h2>
      {!results && !error && <Skeleton label="Loading results" lines={3} />}
      {error && <p className="small muted">{error}</p>}
      {results?.placeholder === true && <p className="badge badge-warn">Example values, not real results</p>}
      {numbers.length > 0 && (
        <div className="stat-tiles" data-testid="insight-tiles">
          {numbers.slice(0, 3).map(([k, v]) => (
            <StatTile key={k} label={label(k)} value={shown(k, v)} />
          ))}
        </div>
      )}
      {percents.length > 1 && (
        <ul className="bar-chart plain-list" aria-label="Headline results" data-testid="insight-chart">
          {percents.map(([k, v]) => (
            <li key={k}>
              <span className="bar-label small">{label(k)}</span>
              <span className="bar-track">
                <span className={`bar-fill${k.startsWith("scratch") ? " is-alt" : ""}`} style={{ transform: `scaleX(${Math.max(0, Math.min(1, v / 100))})` }} />
              </span>
              <span className="bar-value small tabular">{shown(k, v)}</span>
            </li>
          ))}
        </ul>
      )}
      {facts.length > 0 && (
        <p className="small muted">
          {facts.map(([k, v]) => `${k.replace(/_/g, " ")}: ${String(v)}`).join(" · ")}
        </p>
      )}
      {flatSections
        .filter(([, v]) => v !== headlines)
        .map(([name, metrics]) => (
          <table key={name} className="metrics">
            <caption>{name.replace(/_/g, " ")}</caption>
            <tbody>
              {Object.entries(metrics).map(([metric, value]) => (
                <tr key={metric}>
                  <th scope="row">{metric.replace(/_/g, " ")}</th>
                  <td className="mono">{typeof value === "number" ? value.toLocaleString("en-IN", { maximumFractionDigits: 3 }) : String(value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
      {skipped.length > 0 && <p className="small muted">More detail ({skipped.map((k) => k.replace(/_/g, " ")).join(", ")}) is in the evaluation report.</p>}
    </section>
  );
}

function ServerInfo({ capabilities, loading, mock }: { capabilities: ResolvedCapabilities; loading: boolean; mock: boolean }) {
  const features = capabilities.capabilities.features;
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [budget, setBudget] = useState<PlacesBudget | null>(null);
  const sameOrigin = API_URL === "";

  useEffect(() => {
    runtime
      .getHealth()
      .then(setHealth)
      .catch((e: unknown) => setHealthError(e instanceof ApiError ? e.message : "Not reachable"));
  }, []);

  useEffect(() => {
    if (!features.places) return;
    runtime
      .getPlacesBudget()
      .then(setBudget)
      .catch(() => setBudget(null)); // an older server has no budget route: the line is simply not shown
  }, [features.places]);
  const high = budget?.tiers.find((t) => t.tier === "high");

  return (
    <section className="card" data-testid="server-info">
      <h2 className="card-title">Server</h2>
      <dl className="facts">
        <dt>Address</dt>
        <dd className={mock ? undefined : "mono"}>{mock ? "None: demo data on this device" : API_URL || "This site"}</dd>
        <dt>Health</dt>
        <dd data-testid="health">{health ? (health.status === "ok" ? "Working" : health.status) : healthError ?? "Checking…"}</dd>
        {health?.itinerary_store && (
          <>
            <dt>Trips stored in</dt>
            <dd data-testid="store">{health.itinerary_store}</dd>
          </>
        )}
        {high && (
          <>
            <dt>Google lookups</dt>
            <dd data-testid="places-budget">
              This month: {high.used} / {high.cap} (high tier){budget?.paused ? " · paused, saved details shown" : ""}
            </dd>
          </>
        )}
        <dt>Features</dt>
        <dd>{loading ? "Checking…" : SOURCE_TEXT[capabilities.source]}</dd>
        <dt>App</dt>
        <dd>
          Orbis 0.1.0 · {import.meta.env.PROD ? "production build" : "development"}
        </dd>
      </dl>
      <ul className="feature-list">
        {FEATURES.map((f) => (
          <li key={f} data-testid={`feature-${f}`} data-on={features[f] ? "true" : "false"}>
            <span className="mono">{f}</span>
            <span className={features[f] ? "pill pill-on" : "pill"}>{features[f] ? "on" : "off"}</span>
          </li>
        ))}
      </ul>
      {sameOrigin && !mock && (
        <a className="button console-link" href="/console/" data-testid="console-link">
          Open monitoring console
        </a>
      )}
    </section>
  );
}

/** Spec 5 "Limits to state in the UI": what navigation in a web app cannot do. */
function NavigationLimits() {
  return (
    <section className="card" data-testid="navigation-limits">
      <h2 className="card-title">Navigation</h2>
      <ul className="small limits">
        <li>Keep Orbis open and in front. A web app stops following you when the screen locks or the browser goes to the background; while it is in front, Orbis keeps the screen on. Navigating with the phone locked needs the native app (planned).</li>
        <li>No live Google traffic: arrival times use the road network (OSRM) and Orbis’s learned or simulated traffic, or TomTom when the server has a key.</li>
        <li>Spoken directions use your phone’s speech voice, so how they sound depends on the device.</li>
      </ul>
    </section>
  );
}

/** GET /api/learning/summary sends `last_run` as the run record ({ ran_at, ... }); older servers sent the time. */
function lastRunText(lastRun: unknown): string {
  const at = typeof lastRun === "string" ? lastRun : (lastRun as { ran_at?: unknown } | null)?.ran_at;
  return typeof at === "string" ? `Last learning run ${at.replace("T", " ").slice(0, 16)}.` : "The nightly learning run has not happened yet.";
}
