// Phase 4 screens: the shell with clear empty states. Phase 5 replaces each with the real screen.
import { API_URL } from "@shared/api";
import type { ResolvedCapabilities } from "@shared/capabilities";
import { FEATURES } from "@shared/mockRuntime";
import EmptyState from "../shell/EmptyState";
import { hrefFor } from "../shell/routes";
import { useTrip } from "../state/TripContext";

const PLAN_ACTION = { label: "Plan a trip", href: hrefFor("plan") };

export function ItineraryScreen() {
  const trip = useTrip();
  const itinerary = trip.editor.itinerary;
  return (
    <>
      <h1 className="screen-title">Itinerary</h1>
      {trip.status === "ready" && itinerary ? (
        <section className="card" data-testid="itinerary-summary">
          <p className="empty-title">{trip.entry?.title ?? itinerary.region}</p>
          <p className="muted">{itinerary.days.reduce((n, d) => n + d.visits.length, 0)} stops over {itinerary.days.length} days.</p>
        </section>
      ) : (
        <EmptyState title="No trip yet." body="Plan one to get started." action={PLAN_ACTION} />
      )}
    </>
  );
}

export function TripScreen() {
  return (
    <>
      <h1 className="screen-title">Trip</h1>
      <EmptyState title="No trip yet." body="Plan one to get started. Your next stop and live updates show here." action={PLAN_ACTION} />
    </>
  );
}

export function GroupScreen() {
  return (
    <>
      <h1 className="screen-title">Group</h1>
      <EmptyState title="No group trip yet." body="Create a group trip, or join one with the code a friend sent you." />
    </>
  );
}

const SOURCE_TEXT: Record<ResolvedCapabilities["source"], string> = {
  mock: "Demo data (?mock=1): every feature is on.",
  server: "Reported by the server.",
  fallback: "The server did not say, so only the basic features are shown.",
};

export function MoreScreen({ capabilities, loading, mock }: { capabilities: ResolvedCapabilities; loading: boolean; mock: boolean }) {
  const features = capabilities.capabilities.features;

  return (
    <>
      <h1 className="screen-title">More</h1>
      <section className="card" data-testid="server-info">
        <h2 className="card-title">Server</h2>
        <dl className="facts">
          <dt>Address</dt>
          <dd className={mock ? undefined : "mono"}>{mock ? "None: demo data on this device" : API_URL || "This site"}</dd>
          <dt>Features</dt>
          <dd>{loading ? "Checking…" : SOURCE_TEXT[capabilities.source]}</dd>
        </dl>
        <ul className="feature-list">
          {FEATURES.map((f) => (
            <li key={f} data-testid={`feature-${f}`} data-on={features[f] ? "true" : "false"}>
              <span className="mono">{f}</span>
              <span className={features[f] ? "pill pill-on" : "pill"}>{features[f] ? "on" : "off"}</span>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
