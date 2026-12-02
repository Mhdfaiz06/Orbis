import { useEffect, useRef } from "react";

/** Run `fn` now and every `ms` while `enabled` and the page is visible (no polling in a background tab). */
export function usePoll(fn: () => void | Promise<void>, ms: number, enabled: boolean, key: unknown = null) {
  const latest = useRef(fn);
  latest.current = fn;

  useEffect(() => {
    if (!enabled) return;
    let timer: number | undefined;
    let stopped = false;

    const tick = async () => {
      if (document.visibilityState === "visible") {
        try {
          await latest.current();
        } catch (e) {
          console.warn(`Polling failed: ${e instanceof Error ? e.message : String(e)}`);
        }
      }
      if (!stopped) timer = window.setTimeout(tick, ms);
    };

    const onVisible = () => {
      if (document.visibilityState === "visible") {
        window.clearTimeout(timer);
        void tick();
      }
    };

    void tick();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [ms, enabled, key]);
}
