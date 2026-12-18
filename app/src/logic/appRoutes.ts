// Spec 15 section 2: the app's screens as hash routes, and "up one level" for Back. Pure functions (tested in
// shared/tests/appLogic.test.ts).
//   #/            Launch (home)
//   #/plan/<step> Wizard (where, who, days, interests, pace, extras)
//   #/preview     Editable preview
//   #/trip/<id>   Open a trip, then the map home (#/map) with its sheet sections (#/itinerary, #/trip, #/group, #/more)
//   #/nav         Navigation (full-screen map)

export const STEPS = ["where", "who", "days", "interests", "pace", "extras"] as const;
export type StepId = (typeof STEPS)[number];

export const STEP_LABEL: Record<StepId, string> = {
  where: "Where",
  who: "Who",
  days: "Days",
  interests: "Interests",
  pace: "Pace",
  extras: "Extras",
};

export const STEP_TITLE: Record<StepId, string> = {
  where: "Where are you going?",
  who: "Who is travelling?",
  days: "Which days, and when?",
  interests: "What do you like?",
  pace: "How fast?",
  extras: "A few extras",
};

export const SECTIONS = ["itinerary", "trip", "group", "more"] as const;

export type AppRoute =
  | { kind: "launch" }
  | { kind: "wizard"; step: StepId }
  | { kind: "preview" }
  | { kind: "open"; id: string }
  | { kind: "map"; section: string | null }
  | { kind: "nav" }
  | { kind: "intro"; page: "welcome" | "how" };

export const MAP_HASH = "#/map";
export const LAUNCH_HASH = "#/";

export function parseRoute(hash: string): AppRoute {
  const path = hash.replace(/^#\/?/, "").split("?")[0];
  const [head, arg] = path.split("/");
  if (!head) return { kind: "launch" };
  if (head === "plan") return { kind: "wizard", step: (STEPS as readonly string[]).includes(arg) ? (arg as StepId) : "where" };
  if (head === "preview") return { kind: "preview" };
  if (head === "trip" && arg) return { kind: "open", id: decodeURIComponent(arg) };
  if (head === "map") return { kind: "map", section: null };
  if (head === "nav") return { kind: "nav" };
  if (head === "welcome" || head === "how") return { kind: "intro", page: head };
  if ((SECTIONS as readonly string[]).includes(head)) return { kind: "map", section: head };
  return { kind: "launch" };
}

export const stepHash = (step: StepId): string => `#/plan/${step}`;
export const tripHash = (id: string): string => `#/trip/${encodeURIComponent(id)}`;

export function stepIndex(step: StepId): number {
  return STEPS.indexOf(step);
}

/** Back goes up one level: Nav -> Trip map -> Launch; wizard step n -> n-1 -> Launch; preview -> the last step. */
export function parentHash(route: AppRoute): string {
  switch (route.kind) {
    case "nav":
      return MAP_HASH;
    case "wizard": {
      const i = stepIndex(route.step);
      return i > 0 ? stepHash(STEPS[i - 1]) : LAUNCH_HASH;
    }
    case "preview":
      return stepHash(STEPS[STEPS.length - 1]);
    case "map":
      return route.section ? MAP_HASH : LAUNCH_HASH;
    default:
      return LAUNCH_HASH;
  }
}

/** The dock and tabs show only inside a trip (spec 15 U3). */
export const showsDock = (route: AppRoute): boolean => route.kind === "map" || route.kind === "nav";
