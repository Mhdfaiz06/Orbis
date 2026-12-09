// Curated place details in the stop sheet (capability `places`; docs/API_V2.md section 7b). Each value shows where it
// came from; unknown values say so instead of being filled in. Google content carries Google's attribution.
import { useEffect, useState } from "react";
import { ApiError } from "@shared/runtimeApi";
import type { CuratedPlace, OpeningPeriod, PlaceDetails as Details, Provenance } from "@shared/types";
import { runtime } from "../../services";
import { Icon } from "../../shell/icons";
import { Skeleton } from "../../ui/Brand";

const SOURCE_TEXT: Record<string, string> = {
  google: "Google", osm: "OpenStreetMap", wikidata: "Wikidata", website: "Official site", web: "Web",
  review: "Checked", demo: "Example", llm: "AI-tagged", rules: "Rules",
};
const DAYS: OpeningPeriod["day"][] = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
const DAY_NAME: Record<OpeningPeriod["day"], string> = { sun: "Sunday", mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday" };
const REASON_TEXT: Record<string, string> = {
  demo_data: "example data", ambiguous_match: "sources may be different places", hours_conflict: "sources disagree on opening days",
  taxonomy_unmapped: "kind of place not known", closed_permanently: "may be closed for good", closed_temporarily: "may be closed for now",
  outside_kerala: "location looks wrong", website_unreachable: "website did not answer", hours_24h_worship: "24-hour hours look unusual",
};

function Source({ prov }: { prov?: Provenance }) {
  if (!prov) return null;
  const first = prov.source.split("+")[0];
  const label = prov.confidence === "llm" ? "AI-tagged" : prov.confidence === "verified" ? "Checked" : SOURCE_TEXT[first] ?? first;
  return <span className="source-tag">{label}</span>;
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
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    runtime
      .getPlace(poiId)
      .then((d) => alive && setDetails(d))
      .catch((e: unknown) => alive && setError(e instanceof ApiError ? e.message : "Place details are not available right now."));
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

  return (
    <section className="place-details" data-testid="place-details">
      {closed && (
        <p className="badge badge-danger place-closed" data-testid="place-closed">
          <Icon name="warn" size={14} /> {p.status === "CLOSED_PERMANENTLY" ? "Reported closed for good" : "Reported closed for now"} <Source prov={prov.status} />
        </p>
      )}
      <ul className="place-rows plain-list">
        <li data-testid="place-hours">
          <Icon name="clock" size={18} />
          <span>{hours ? <span className={hours.open ? "" : "place-shut"}>{hours.text}</span> : <span className="muted">Opening hours not known</span>}</span>
          <Source prov={hours ? prov.opening_hours : undefined} />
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
          <Source prov={p.phone ? prov.phone : undefined} />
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
          <Source prov={p.website ? prov.website : undefined} />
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
          <Source prov={p.rating !== null ? prov.rating : undefined} />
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
      {fromGoogle && <p className="small muted place-attribution">Some details from Google Maps.</p>}
    </section>
  );
}
