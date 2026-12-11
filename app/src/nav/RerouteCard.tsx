// The reroute card: slides up at the bottom of the map (not a page). Reason, time saved or lost, Accept / Keep
// current, and a 20 s bar: no answer keeps the current route.
import { useEffect, useState } from "react";
import { REROUTE_TIMEOUT_MS } from "@shared/navigation";
import type { RerouteOffer } from "./useRerouteOffers";

interface Props {
  offer: RerouteOffer;
  busy: boolean;
  onAccept: () => void;
  onKeep: (auto: boolean) => void;
}

export default function RerouteCard({ offer, busy, onAccept, onKeep }: Props) {
  const [left, setLeft] = useState(REROUTE_TIMEOUT_MS);
  useEffect(() => {
    const started = Date.now();
    setLeft(REROUTE_TIMEOUT_MS);
    const t = window.setInterval(() => {
      const rest = REROUTE_TIMEOUT_MS - (Date.now() - started);
      setLeft(rest);
      if (rest <= 0) {
        window.clearInterval(t);
        onKeep(true);
      }
    }, 250);
    return () => window.clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [offer.key]);

  return (
    <section className="reroute-card" role="alertdialog" aria-labelledby="reroute-reason" data-testid="reroute-card" data-kind={offer.kind}>
      <h2 className="reroute-reason" id="reroute-reason">
        {offer.reason}
      </h2>
      {(offer.delta || offer.detail) && (
        <p className="small reroute-meta">
          {offer.delta && <strong data-testid="reroute-delta">{offer.delta}</strong>}
          {offer.delta && offer.detail && " · "}
          {offer.detail}
        </p>
      )}
      <div className="reroute-actions">
        <button type="button" className="button button-primary" onClick={onAccept} disabled={busy} data-testid="reroute-accept">
          {busy ? "Applying…" : "Accept"}
        </button>
        <button type="button" className="button" onClick={() => onKeep(false)} disabled={busy} data-testid="reroute-keep">
          Keep current
        </button>
      </div>
      <span className="reroute-timer" style={{ transform: `scaleX(${Math.max(0, left) / REROUTE_TIMEOUT_MS})` }} aria-hidden="true" />
      <span className="sr-only">Keeps the current route in {Math.ceil(Math.max(0, left) / 1000)} seconds without an answer.</span>
    </section>
  );
}
