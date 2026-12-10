// Alerts for the open trip (spec 9): polled every 5 s (well inside one monitor interval), in the planning view and
// while navigating. Dismissed alerts stay hidden for this session.
import { useCallback, useEffect, useRef, useState } from "react";
import type { Alert } from "@shared/types";
import { runtime } from "../services";

export const ALERT_POLL_MS = 5000;

export function useAlerts(itineraryId: string | null, enabled: boolean) {
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const dismissed = useRef<Set<string>>(new Set());
  const [, bump] = useState(0);

  useEffect(() => {
    if (!enabled || !itineraryId) {
      setAlerts([]);
      return;
    }
    let stopped = false;
    const tick = async () => {
      try {
        const list = await runtime.getAlerts(itineraryId);
        if (!stopped) setAlerts(list);
      } catch {
        /* the next poll tries again */
      }
    };
    void tick();
    const t = window.setInterval(() => void tick(), ALERT_POLL_MS);
    return () => {
      stopped = true;
      window.clearInterval(t);
    };
  }, [itineraryId, enabled]);

  const dismiss = useCallback((id: string) => {
    dismissed.current.add(id);
    bump((n) => n + 1);
  }, []);

  return { alerts: alerts.filter((a) => !dismissed.current.has(a.id)), all: alerts, dismiss };
}
