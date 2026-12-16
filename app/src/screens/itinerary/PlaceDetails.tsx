// Curated place details in the stop sheet (capability `places`; docs/API_V2.md section 7b, spec 11). Each value shows
// where it came from and how old it is; stale Google data says "may be out of date"; hours that are not fresh Google
// hours are "unverified". Google content carries the "Google Maps" attribution in the same card (Google's policy).
// "Refresh details" asks the server for a new lookup, which is budgeted and allowed once per place per hour.
import { useEffect, useState } from "react";
import { ApiError } from "@shared/runtimeApi";
import { REFUSAL_TEXT, ageText, factChips, hoursVerified, sourceLabel } from "@shared/placeFacts";
import type { CuratedPlace, OpeningPeriod, PlaceDetails as Details, PlaceInsights, Provenance } from "@shared/types";
import { runtime } from "../../services";
import { Icon } from "../../shell/icons";
import { useAppNow } from "../../state/ModeContext";
import { Skeleton } from "../../ui/Brand";
const DAYS: OpeningPeriod["day"][] = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
const DAY_SHORT = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS_SHORT = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAY_NAME: Record<OpeningPeriod["day"], string> = { sun: "Sunday", mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday" };
const REASON_TEXT: Record<string, string> = {
  demo_data: "example data", ambiguous_match: "sources may be different places", hours_conflict: "sources disagree on opening days",
  taxonomy_unmapped: "kind of place not known", closed_permanently: "may be closed for good", closed_temporarily: "may be closed for now",
  outside_kerala: "location looks wrong", website_unreachable: "website did not answer", hours_24h_worship: "24-hour hours look unusual",
};

function Source({ prov, now }: { prov?: Provenance; now?: string }) {
  if (!prov) return null;
  const label = sourceLabel(prov);
  const age = now ? ageText(prov.fetched_at, now) : null;
  return (
    <span className={`source-tag${prov.stale ? " source-stale" : ""}`} data-testid="source-tag" data-source={prov.source.split("+")[0]}>
      {label}
      {age ? ` · updated ${age}` : ""}
      {prov.stale ? " · may be out of date" : ""}
    </span>
  );
}

/** "Open 09:00–17:30" for the weekday of `date` (YYYY-MM-DD), "Closed on Saturday", or null when hours are unknown. */
export function hoursOn(place: CuratedPlace, date: string): { text: string; open: boolean } | null {
  if (!place.opening_hours) return null;
  const [y, m, d] = date.split("-").map(Number);
  const day = DAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
  const periods = place.opening_hours.periods.filter((p) => p.day === day);
  if (periods.length === 0) return { text: `Closed on ${DAY_NAME[day]}`, open: false };
  if (periods.some((p) => p.open === "00:00" && p.close === "24:00")) return { text: "Open 24 hours", open: true };
  return { text: `Open ${periods.map((p) => `${p.open}–${p.close}`).join(", ")}`, open: true };
}

function host(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

export default function PlaceDetails({ poiId, date }: { poiId: string; date: string }) {
  const [details, setDetails] = useState<Details | null>(null);
  const [insights, setInsights] = useState<PlaceInsights | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const now = useAppNow(60000);

  async function refresh() {
    setRefreshing(true);
    setRefused(null);
    try {
      const next = await runtime.refreshPlace(poiId);
      setDetails(next);
      setRefused(next.refused ?? null);
    } catch (e: unknown) {
      setRefused(e instanceof ApiError ? e.message : "Could not refresh right now.");
    } finally {
      setRefreshing(false);
    }
  }

  useEffect(() => {
    let alive = true;
    runtime
      .getPlace(poiId)
      .then((d) => alive && setDetails(d))
      .catch((e: unknown) => alive && setError(e instanceof ApiError ? e.message : "Place details are not available right now."));
    runtime
      .getPlaceInsights(poiId)
      .then((ins) => alive && setInsights(ins))
      .catch(() => alive && setInsights(null));
    return () => {
      alive = false;
    };
  }, [poiId]);

  if (error) return <p className="small muted" data-testid="place-error">{error}</p>;
  if (!details) return <Skeleton label="Loading place details" lines={3} />;

  const p = details.place;
  const prov = p.provenance;
  const hours = hoursOn(p, date);
  const fromGoogle = Object.values(prov).some((x) => x.source.split("+").includes("google"));
  const closed = p.status === "CLOSED_PERMANENTLY" || p.status === "CLOSED_TEMPORARILY";
  const chips = factChips(p, hours?.open ? hours.text : null, now);
  const refreshState = details.refresh;
  const paused = details.budget?.paused || refreshState?.state === "paused";

  return (
    <section className="place-details" data-testid="place-details">
      {chips.length > 0 && (
        <ul className="fact-chips plain-list" data-testid="fact-chips">
          {chips.map((c) => (
            <li key={c.kind} className={`fact-chip${c.warn ? " fact-chip-warn" : ""}`} data-kind={c.kind}>
              {c.text}
            </li>
          ))}
        </ul>
      )}
      {closed && (
        <p className="badge badge-danger place-closed" data-testid="place-closed">
          <Icon name="warn" size={14} /> {p.status === "CLOSED_PERMANENTLY" ? "Reported closed for good" : "Reported closed for now"} <Source prov={prov.status} />
        </p>
      )}
      <ul className="place-rows plain-list">
        <li data-testid="place-hours">
          <Icon name="clock" size={18} />
          <span>{hours ? <span className={hours.open ? "" : "place-shut"}>{hours.text}</span> : <span className="muted">Opening hours not known</span>}</span>
          <Source prov={hours ? prov.opening_hours : undefined} now={now} />
          {hours && !hoursVerified(prov.opening_hours) && (
            <span className="badge badge-warn" data-testid="hours-unverified" title="Not confirmed by Google recently; the plan leaves 30 minutes before closing.">
              unverified
            </span>
          )}
        </li>
        <li data-testid="place-phone">
          <Icon name="phone" size={18} />
          {p.phone ? (
            <a href={`tel:${p.phone}`} className="place-link">
              {p.phone}
            </a>
          ) : (
            <span className="muted">Phone not known</span>
          )}
          <Source prov={p.phone ? prov.phone : undefined} now={now} />
        </li>
        <li data-testid="place-website">
          <Icon name="external" size={18} />
          {p.website ? (
            <a href={p.website} target="_blank" rel="noopener noreferrer" className="place-link">
              {host(p.website)}
            </a>
          ) : (
            <span className="muted">No website known</span>
          )}
          <Source prov={p.website ? prov.website : undefined} now={now} />
        </li>
        <li data-testid="place-rating">
          <Icon name="sparkle" size={18} />
          {p.rating !== null ? (
            <span className="tabular">
              {p.rating.toFixed(1)} of 5{p.rating_count ? ` from ${p.rating_count.toLocaleString("en-IN")} reviews` : ""}
            </span>
          ) : (
            <span className="muted">Not rated</span>
          )}
          <Source prov={p.rating !== null ? prov.rating : undefined} now={now} />
        </li>
        <li data-testid="place-fee">
          <Icon name="ticket" size={18} />
          {p.entry_fee && p.entry_fee.source ? (
            <span>
              {p.entry_fee.amount === 0 ? "Free entry" : p.entry_fee.amount !== null ? `${p.entry_fee.currency === "INR" || !p.entry_fee.currency ? "₹" : `${p.entry_fee.currency} `}${p.entry_fee.amount}${p.entry_fee.per ? ` per ${p.entry_fee.per}` : ""}` : "Fee varies"}{" "}
              <a href={p.entry_fee.source} target="_blank" rel="noopener noreferrer" className="small">
                source
              </a>
            </span>
          ) : (
            <span className="muted">Entry fee not known</span>
          )}
        </li>
      </ul>
      {p.booking?.url && (
        <a className="button button-small button-sage" href={p.booking.url} target="_blank" rel="noopener noreferrer" data-testid="place-booking">
          {p.booking.required ? "Book (required)" : "Book tickets"}
        </a>
      )}
      {(p.safety || (p.monsoon_risk && p.monsoon_risk !== "unknown" && p.monsoon_risk !== "low")) && (
        <p className="small place-safety" data-testid="place-safety">
          {p.monsoon_risk === "high" ? "High monsoon risk (landslides, flooding or slippery paths). " : p.monsoon_risk === "medium" ? "Some monsoon risk in the rains. " : ""}
          {p.safety ?? ""} <Source prov={prov.safety ?? prov.monsoon_risk} />
        </p>
      )}
      <p className="small muted place-meta" data-testid="place-meta">
        {p.fetched_at ? `Last checked ${p.fetched_at.slice(0, 10)}` : "Not checked yet"}
        {details.enrichment === "pending" ? " · still checking more sources" : ""}
        {p.requires_verification && (
          <span className="badge badge-warn place-unverified" data-testid="place-unverified" title={p.verification_reasons.map((r) => REASON_TEXT[r] ?? r).join(", ")}>
            Unverified
          </span>
        )}
      </p>
      {p.requires_verification && p.verification_reasons.length > 0 && (
        <p className="small muted">Why: {p.verification_reasons.map((r) => REASON_TEXT[r] ?? r.replace(/_/g, " ")).join("; ")}.</p>
      )}
      {refreshState && refreshState.state !== "no_key" && (
        <div className="place-refresh" data-testid="place-refresh" data-state={refreshing ? "refreshing" : refreshState.state}>
          <button
            type="button"
            className="button button-small"
            onClick={() => void refresh()}
            disabled={refreshing || refreshState.state !== "ready"}
            data-testid="refresh-details"
          >
            <Icon name="retry" size={14} /> {refreshing ? "Refreshing…" : "Refresh details"}
          </button>
          {!refreshing && refreshState.state === "rate_limited" && (
            <span className="small muted" data-testid="refresh-note">
              Refreshed recently{refreshState.retry_in_min ? `; again in ${refreshState.retry_in_min} min` : ""}.
            </span>
          )}
        </div>
      )}
      {paused && (
        <p className="small muted" data-testid="places-paused">
          Live Google details are paused for this month. Showing saved details.
        </p>
      )}
      {refused && refused !== "budget_paused" && (
        <p className="small muted" data-testid="refresh-refused">
          {REFUSAL_TEXT[refused] ?? refused}
        </p>
      )}
      {fromGoogle && (
        <p className="small muted place-attribution" data-testid="google-attribution">
          Details from <span translate="no" className="notranslate">Google Maps</span>
        </p>
      )}
      <PlaceInsightsBlock insights={insights} date={date} />
    </section>
  );
}

function PlaceInsightsBlock({ insights, date }: { insights: PlaceInsights | null; date: string }) {
  if (!insights) return null;

  const tripMonth = Number(date.slice(5, 7));
  const seasonEntry =
    insights.season?.find((s) => s.month === tripMonth) ?? insights.season?.[0];
  const hazardEntry =
    insights.hazard?.find((h) => h.month === tripMonth) ?? insights.hazard?.[0];
  const hasVisits = typeof insights.learned_visits === "number";
  const hasTrend = typeof insights.trend === "string" && insights.trend.length > 0;
  const peaks = (insights.peak_hours ?? []).slice(0, 3);
  const hasSeason = typeof seasonEntry?.demand_index === "number";
  const hasHazard = typeof hazardEntry?.level === "string" && hazardEntry.level.length > 0;

  if (!hasSeason && !hasHazard && !hasVisits && !hasTrend && peaks.length === 0) {
    return null;
  }

  const hazardClass =
    hazardEntry?.level === "high"
      ? "badge badge-danger"
      : hazardEntry?.level === "medium"
        ? "badge badge-warn"
        : "badge badge-ok";

  return (
    <div className="place-insights" data-testid="place-insights">
      <p className="small place-insights-title">Place insights</p>
      <div className="place-insights-chips">
        {hasSeason && seasonEntry && (
          <span className="badge" data-testid="insights-season">
            {MONTHS_SHORT[seasonEntry.month] || `Month ${seasonEntry.month}`}:{" "}
            {Math.round(seasonEntry.demand_index * 100)}% seasonal demand (estimated)
          </span>
        )}
        {hasHazard && hazardEntry && (
          <span className={hazardClass} data-testid="insights-hazard">
            {hazardEntry.level[0].toUpperCase() + hazardEntry.level.slice(1)} rain hazard, typical for{" "}
            {MONTHS_SHORT[hazardEntry.month] || `month ${hazardEntry.month}`}
          </span>
        )}
        {hasTrend && (
          <span className="badge" data-testid="insights-trend">
            Trend: {insights.trend}
          </span>
        )}
        {hasVisits && (
          <span className="badge" data-testid="insights-visits">
            {insights.learned_visits} Orbis visits
          </span>
        )}
      </div>
      {peaks.length > 0 && (
        <p className="small muted place-insights-peaks" data-testid="insights-peaks">
          Peak hours:{" "}
          {peaks
            .map(
              (p) =>
                `${DAY_SHORT[p.weekday] ?? `Day ${p.weekday}`} ${String(p.hour).padStart(2, "0")}:00 (${p.level})`,
            )
            .join(", ")}
        </p>
      )}
    </div>
  );
}
