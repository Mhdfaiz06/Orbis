// State the map and the sheet share: which day is shown, and a stop to open (tapped on the map).
import { createContext, useContext, useMemo, useState, type ReactNode } from "react";

interface HomeState {
  day: number | null;
  setDay: (day: number) => void;
  /** A stop tapped on the map: the Itinerary section opens its sheet. `n` changes on every tap. */
  focus: { poiId: string; n: number } | null;
  focusStop: (poiId: string) => void;
}

const HomeContext = createContext<HomeState | null>(null);

export function HomeProvider({ children }: { children: ReactNode }) {
  const [day, setDay] = useState<number | null>(null);
  const [focus, setFocus] = useState<{ poiId: string; n: number } | null>(null);
  const value = useMemo<HomeState>(
    () => ({ day, setDay, focus, focusStop: (poiId) => setFocus((f) => ({ poiId, n: (f?.n ?? 0) + 1 })) }),
    [day, focus],
  );
  return <HomeContext.Provider value={value}>{children}</HomeContext.Provider>;
}

/** Null outside the map home (screens still work on their own). */
export function useHome(): HomeState | null {
  return useContext(HomeContext);
}
