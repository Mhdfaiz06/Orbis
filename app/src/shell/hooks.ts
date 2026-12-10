import { useCallback, useEffect, useState } from "react";
import { HOME_HASH, hrefFor, sectionFromHash, tabFromHash, type TabDef, type TabId } from "./routes";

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

/** The map home's sheet section. An old route (#/plan, #/trip, ...) opens its section and the address becomes #/
 * once capabilities are known (a section that appears with them, like Group, still opens). `onRoute` runs when a
 * route opened a section (to raise the sheet). */
export function useSheetSection(
  visible: TabDef[],
  ready: boolean,
  fallback: TabId,
  onRoute: (tab: TabId) => void,
): [TabId, (tab: TabId) => void] {
  const [section, setSection] = useState<TabId>(() => sectionFromHash(window.location.hash, visible) ?? fallback);

  useEffect(() => {
    const apply = () => {
      const named = sectionFromHash(window.location.hash, visible);
      if (named === null) return;
      setSection(named);
      onRoute(named);
      if (ready) window.history.replaceState(window.history.state, "", HOME_HASH);
    };
    apply();
    window.addEventListener("hashchange", apply);
    return () => window.removeEventListener("hashchange", apply);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible.map((t) => t.id).join(","), ready]);

  return [section, setSection];
}
