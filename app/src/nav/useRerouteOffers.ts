// Reroute offers while navigating (docs/webapp/5_MAPS_UX_PROMPT.md "Reroute"): a monitor proposal (traffic,
// weather, closure, crowd, late; the existing endpoints and decision score), leaving the route (> 40 m for > 8 s), or
// the Reroute button. One card at a time. Accept: the proposal is applied (or the new line used) and the route is
// swapped in place. Keep current, or no answer in 20 s: kept; a proposal is declined with a note, which the
// monitor's threshold learning counts.
import { useCallback, useEffect, useRef, useState } from "react";
import { deltaText, type NavLeg } from "@shared/navigation";
import type { Proposal } from "@shared/types";
import { useTrip } from "../state/TripContext";
import { PROPOSAL_POLL_MS } from "../screens/trip/tripLogic";
import type { Navigation } from "./useNavigation";

export interface RerouteOffer {
  key: string;
  kind: "proposal" | "off_route" | "manual";
  reason: string;
  delta: string | null;
  detail: string | null;
  proposal?: Proposal;
  leg?: NavLeg;
}

const OFF_ROUTE_QUIET_MS = 60_000;

/** `day`: the day being driven; only proposals that change it pop up (others wait in the Trip section). */
export function useRerouteOffers(nav: Navigation, day: number | null) {
  const { editor, backend } = useTrip();
  const itinerary = editor.itinerary;
  const [offer, setOffer] = useState<RerouteOffer | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const dismissed = useRef<Set<string>>(new Set());
  const quietUntil = useRef(0);
  const offerRef = useRef<RerouteOffer | null>(null);
  offerRef.current = offer;

  const tell = useCallback((text: string) => {
    setNotice(text);
    window.setTimeout(() => setNotice((n) => (n === text ? null : n)), 4000);
  }, []);

  // monitor proposals
  useEffect(() => {
    if (!nav.active || !itinerary || !backend) return;
    let stopped = false;
    const check = async () => {
      if (offerRef.current) return;
      try {
        const pending = await backend.proposals(itinerary.itinerary_id);
        // a proposal that changes the day being driven, or touches a stop still ahead today (spec 9)
        const ahead = new Set((itinerary.days.find((d) => d.day === day)?.visits ?? []).filter((v) => (v.status ?? "planned") === "planned").map((v) => v.poi_id));
        const today = (x: Proposal) =>
          day === null || x.changes.some((c) => c.day === day || ahead.has(c.poi_id)) || x.impacts.some((i) => i.day === day || ahead.has(i.poi_id));
        for (const x of pending) if (!today(x)) console.debug(`Proposal ${x.id} hidden while navigating: it changes another day.`);
        const p = pending.find((x) => !dismissed.current.has(x.id) && today(x));
        if (!stopped && p && !offerRef.current) {
          const minutes = p.delta?.travel_minutes ?? 0;
          setOffer({
            key: `proposal:${p.id}`,
            kind: "proposal",
            reason: p.reason,
            delta: minutes ? deltaText(minutes * 60) : null,
            detail: p.changes.length ? `${p.changes.filter((c) => c.day === day).length || p.changes.length} change${p.changes.length === 1 ? "" : "s"} to today` : null,
            proposal: p,
          });
        }
      } catch {
        /* the next poll tries again */
      }
    };
    void check();
    const timer = window.setInterval(() => void check(), PROPOSAL_POLL_MS);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [nav.active, itinerary?.itinerary_id, backend, itinerary, day]);

  const offerRouteFromHere = useCallback(
    async (kind: "off_route" | "manual") => {
      const leg = await nav.routeFromHere().catch(() => null);
      if (!leg) return;
      const now = nav.progress?.remaining_s ?? leg.duration_s;
      setOffer({
        key: `${kind}:${Date.now()}`,
        kind,
        reason: leg.no_alternative
          ? "No road around the closure was found: this route still goes through it. You can wait, or replan from here."
          : kind === "off_route"
            ? "You left the route."
            : "A new route from where you are.",
        delta: leg.no_alternative ? null : deltaText(leg.duration_s - now),
        detail: `To ${leg.name}`,
        leg,
      });
    },
    [nav],
  );

  // leaving the route
  useEffect(() => {
    if (!nav.active || !nav.offRoute || offerRef.current || Date.now() < quietUntil.current) return;
    quietUntil.current = Date.now() + OFF_ROUTE_QUIET_MS;
    void offerRouteFromHere("off_route");
  }, [nav.active, nav.offRoute, offerRouteFromHere]);

  useEffect(() => {
    if (!nav.active) setOffer(null);
  }, [nav.active]);

  const accept = useCallback(async () => {
    const o = offerRef.current;
    if (!o) return;
    setBusy(true);
    try {
      if (o.kind === "proposal" && o.proposal) {
        dismissed.current.add(o.proposal.id);
        const result = await editor.acceptProposal(o.proposal.id);
        if (!result.ok) {
          tell(result.message ?? "The change could not be applied.");
          return;
        }
        nav.rerouteNext(); // the next position routes from here to today's (new) next stop
        tell("Plan changed. New route from here.");
      } else if (o.leg) {
        nav.swapLeg(o.leg);
        tell("New route.");
      }
      setOffer(null);
    } finally {
      setBusy(false);
    }
  }, [editor, nav, tell]);

  const keep = useCallback(
    async (auto: boolean) => {
      const o = offerRef.current;
      if (!o) return;
      setOffer(null);
      if (o.kind === "proposal" && o.proposal && backend) {
        dismissed.current.add(o.proposal.id);
        const note = auto ? "Kept the current route: no answer within 20 s while navigating." : "Kept the current route while navigating.";
        await backend.declineProposal(o.proposal.id, note).catch(() => undefined);
      } else {
        quietUntil.current = Date.now() + OFF_ROUTE_QUIET_MS;
      }
    },
    [backend],
  );

  return { offer, busy, notice, accept, keep, manual: () => void offerRouteFromHere("manual") };
}
