import { useCallback, useEffect, useState } from "react";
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
