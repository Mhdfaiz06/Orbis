// 5.5 More: My trips (5.6), install, permissions centre, mode switch, insights, server facts, console link.
import { useEffect, useState } from "react";
import { API_URL } from "@shared/api";
import type { ResolvedCapabilities } from "@shared/capabilities";
import { FEATURES } from "@shared/mockRuntime";
import { ApiError } from "@shared/runtimeApi";
import type { Health, ModeState, Results } from "@shared/types";
import { isIos, promptInstall, useInstallState } from "../../pwa/install";
import { PUSH_NOT_SET_UP, isSubscribed, pushSupported, subscribeToPush } from "../../pwa/push";
import { serviceWorkerSupported } from "../../pwa/register";
import { wakeLockSupported } from "../../pwa/wakeLock";
import { PERMISSION_TEXT, locationPermission, notificationPermission, requestLocation, requestNotifications, type PermissionView } from "../../pwa/permissions";
import { runtime } from "../../services";
import { useTrip } from "../../state/TripContext";
import type { TripEntry } from "../../state/myTrips";
import { ErrorLine, Spinner } from "../../ui/Feedback";
import { ConfirmDialog } from "../../ui/Sheet";

interface Props {
  capabilities: ResolvedCapabilities;
  loading: boolean;
  mock: boolean;
  mode: ModeState["mode"] | null;
  onModeChanged: () => void;
  onOpenTrip: () => void;
}

const SOURCE_TEXT: Record<ResolvedCapabilities["source"], string> = {
  mock: "Demo data (?mock=1): every feature is on.",
  server: "Reported by the server.",
  fallback: "The server did not say, so only the basic features are shown.",
};

export default function MoreScreen({ capabilities, loading, mock, mode, onModeChanged, onOpenTrip }: Props) {
  const features = capabilities.capabilities.features;
  return (
    <div className="more stack">
      <h1 className="screen-title">More</h1>
      <MyTrips onOpenTrip={onOpenTrip} />
      <Install />
      <Permissions push={features.push} />
      {features.mode && <ModeSwitch mode={mode} onChanged={onModeChanged} />}
      {features.results && <Insights />}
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
          body={`${removing.title} is removed from this device's list only. It stays on the server, and anyone you shared it with keeps it.`}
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
      {state === "manual" && <p className="small muted">Open your browser's menu and choose “Install app” or “Add to Home screen”. On a phone this works best over HTTPS.</p>}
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
      {notify === "denied" && <p className="small muted">Blocked permissions can be changed in the browser's site settings.</p>}
    </section>
  );
}

function ModeSwitch({ mode, onChanged }: { mode: ModeState["mode"] | null; onChanged: () => void }) {
  const [asking, setAsking] = useState<ModeState["mode"] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const target: ModeState["mode"] = mode === "live" ? "sim" : "live";
  const label = (m: ModeState["mode"]) => (m === "live" ? "Live" : "Simulation");

  async function switchTo(next: ModeState["mode"]) {
    setAsking(null);
    setError(null);
    try {
      await runtime.setMode({ mode: next });
      onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The mode could not be changed.");
    }
  }

  return (
    <section className="card" data-testid="mode">
      <h2 className="card-title">Mode</h2>
      <p className="small">
        Now: <strong data-testid="mode-now">{mode ? label(mode) : "…"}</strong>.{" "}
        {mode === "sim" ? "Time, weather and traffic come from the simulator." : "Real time, live weather and your phone's position."}
      </p>
      {mode && (
        <button type="button" className="button" onClick={() => setAsking(target)} data-testid="mode-switch">
          Switch to {label(target)}
        </button>
      )}
      <ErrorLine text={error} />
      {asking && (
        <ConfirmDialog
          title={`Switch to ${label(asking)}?`}
          body={asking === "live" ? "Simulated events, closures and traffic are cleared. Orbis uses real time and live data." : "Orbis uses a virtual clock and made-up events. Live data is ignored until you switch back."}
          confirmLabel={`Switch to ${label(asking)}`}
          testId="mode-dialog"
          onCancel={() => setAsking(null)}
          onConfirm={() => void switchTo(asking)}
        />
      )}
    </section>
  );
}

function Insights() {
  const [results, setResults] = useState<Results | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    runtime
      .getResults()
      .then(setResults)
      .catch((e: unknown) => setError(e instanceof ApiError ? e.message : "Results are not available."));
  }, []);

  const sections = results ? Object.entries(results).filter(([, v]) => v !== null && typeof v === "object") : [];
  const facts = results ? Object.entries(results).filter(([, v]) => v === null || typeof v !== "object") : [];

  return (
    <section className="card" data-testid="insights">
      <h2 className="card-title">Insights</h2>
      {!results && !error && <Spinner label="Loading results…" />}
      {error && <p className="small muted">{error}</p>}
      {results?.placeholder === true && <p className="badge badge-warn">Example values, not real results</p>}
      {facts
        .filter(([k]) => k !== "placeholder")
        .map(([k, v]) => (
          <p key={k} className="small muted">
            {k.replace(/_/g, " ")}: {String(v)}
          </p>
        ))}
      {sections.map(([name, metrics]) => (
        <table key={name} className="metrics">
          <caption>{name.replace(/_/g, " ")}</caption>
          <tbody>
            {Object.entries(metrics as Record<string, unknown>).map(([metric, value]) => (
              <tr key={metric}>
                <th scope="row">{metric.replace(/_/g, " ")}</th>
                <td className="mono">{typeof value === "number" ? value.toLocaleString("en-IN", { maximumFractionDigits: 3 }) : String(value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ))}
    </section>
  );
}

function ServerInfo({ capabilities, loading, mock }: { capabilities: ResolvedCapabilities; loading: boolean; mock: boolean }) {
  const features = capabilities.capabilities.features;
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const sameOrigin = API_URL === "";

  useEffect(() => {
    runtime
      .getHealth()
      .then(setHealth)
      .catch((e: unknown) => setHealthError(e instanceof ApiError ? e.message : "Not reachable"));
  }, []);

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
