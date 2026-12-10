// Tabs and hash routes (#/plan, #/itinerary, #/trip, #/group, #/more). Pure functions, no React, so the rules are
// easy to port: a tab whose feature is off is hidden, and a hidden or unknown route shows Plan.
import type { FeatureName } from "@shared/types";

export type TabId = "plan" | "itinerary" | "trip" | "group" | "more";

export interface TabDef {
  id: TabId;
  label: string;
  /** Hidden unless this capability is on. */
  requires?: FeatureName;
}

export const TABS: TabDef[] = [
  { id: "plan", label: "Plan" },
  { id: "itinerary", label: "Itinerary" },
  { id: "trip", label: "Trip" },
  { id: "group", label: "Group", requires: "groups" },
  { id: "more", label: "More" },
];

export const DEFAULT_TAB: TabId = "plan";

export function visibleTabs(features: Record<FeatureName, boolean>): TabDef[] {
  return TABS.filter((t) => !t.requires || features[t.requires]);
}

/** "#/trip" -> "trip". Unknown or hidden routes give the default tab. The hash is left as it is, so a tab that
 * appears once capabilities have loaded is shown then. */
export function tabFromHash(hash: string, visible: TabDef[]): TabId {
  const id = hash.replace(/^#\/?/, "").split(/[/?]/)[0];
  return visible.find((t) => t.id === id)?.id ?? DEFAULT_TAB;
}

export const hrefFor = (id: TabId): string => `#/${id}`;

/** The map home (docs/webapp/5_MAPS_UX_PROMPT.md): "#/" is the map; an old route ("#/trip") names a sheet section.
 * Returns the section a hash asks for (a hidden or unknown one gives Plan), or null for "#/" and "". */
export function sectionFromHash(hash: string, visible: TabDef[]): TabId | null {
  const id = hash.replace(/^#\/?/, "").split(/[/?]/)[0];
  if (!id) return null;
  return visible.find((t) => t.id === id)?.id ?? DEFAULT_TAB;
}

export const HOME_HASH = "#/";
