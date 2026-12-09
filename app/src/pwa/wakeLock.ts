// Keep the screen on while the Trip screen is open and sharing the location (6.2). Feature-detected: browsers without
// the Screen Wake Lock API do nothing. The browser drops the lock when the page is hidden, so it is taken again when the
// page is shown.
import { useEffect } from "react";

export function wakeLockSupported(): boolean {
  return typeof navigator !== "undefined" && "wakeLock" in navigator;
}

export function useWakeLock(active: boolean): void {
  useEffect(() => {
    if (!active || !wakeLockSupported()) return;
    let lock: WakeLockSentinel | null = null;
    let alive = true;

    const take = async () => {
      if (document.visibilityState !== "visible" || (lock && !lock.released)) return;
      try {
        const next = await navigator.wakeLock.request("screen");
        if (alive) lock = next;
        else void next.release();
      } catch (e) {
        // Refused (low battery, policy): the trip still works, the screen may just turn off.
        console.warn(`Screen stays-on is not available: ${e instanceof Error ? e.message : String(e)}`);
      }
    };

    void take();
    document.addEventListener("visibilitychange", take);
    return () => {
      alive = false;
      document.removeEventListener("visibilitychange", take);
      if (lock && !lock.released) void lock.release();
    };
  }, [active]);
}
