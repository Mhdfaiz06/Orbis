import { useCallback, useEffect, useState } from "react";
import type { RuntimeApi } from "@shared/runtimeApi";
import type { ModeState } from "@shared/types";
import { hrefFor, tabFromHash, type TabDef, type TabId } from "./routes";

/** Current tab from location.hash; navigate() changes the hash, so the back button works. */
export function useHashRoute(visible: TabDef[]): [TabId, (tab: TabId) => void] {
  const [hash, setHash] = useState(() => window.location.hash);

  useEffect(() => {
    const onChange = () => setHash(window.location.hash);
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);

  const navigate = useCallback((tab: TabId) => {
    window.location.hash = hrefFor(tab);
  }, []);

  return [tabFromHash(hash, visible), navigate];
}

/** navigator.onLine, kept up to date. */
export function useOnline(): boolean {
  const [online, setOnline] = useState(() => navigator.onLine);

  useEffect(() => {
    const up = () => setOnline(true);
    const down = () => setOnline(false);
    window.addEventListener("online", up);
    window.addEventListener("offline", down);
    return () => {
      window.removeEventListener("online", up);
      window.removeEventListener("offline", down);
    };
  }, []);

  return online;
}

/** GET /api/mode when the server has the mode feature; null until known, or when it fails (logged).
 * reload() asks again (after the More screen switches the mode). */
export function useMode(api: Pick<RuntimeApi, "getMode">, enabled: boolean): { mode: ModeState["mode"] | null; reload: () => void } {
  const [mode, setMode] = useState<ModeState["mode"] | null>(null);
  const [asked, setAsked] = useState(0);

  useEffect(() => {
    if (!enabled) {
      setMode(null);
      return;
    }
    let alive = true;
    api
      .getMode()
      .then((state) => {
        if (alive) setMode(state.mode);
      })
      .catch((e: unknown) => console.warn(`Mode unavailable: ${e instanceof Error ? e.message : String(e)}`));
    return () => {
      alive = false;
    };
  }, [api, enabled, asked]);

  const reload = useCallback(() => setAsked((n) => n + 1), []);
  return { mode, reload };
}
