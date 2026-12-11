// The map home's bottom sheet: three snap points (peek / half / full) and where a drag ends. Pure functions.
import type { TabId } from "../shell/routes";

export type Snap = "peek" | "half" | "full";

/** How far a section opens the sheet when it is chosen. */
export const SECTION_SNAP: Record<TabId, Snap> = { plan: "full", itinerary: "half", trip: "half", group: "full", more: "full" };
export const SNAP_RANK: Record<Snap, number> = { peek: 0, half: 1, full: 2 };

/** The navy dock floats over the sheet's foot (app/design.md 4): 64 px tall, 16 px from the bottom. */
export const DOCK_SPACE_PX = 88;
/** Peek shows the summary (title, one line, the next stop) above the dock. */
export const PEEK_PX = 112 + DOCK_SPACE_PX;
/** Space kept above a full sheet for the floating top bar: on phones it has two rows (search and weather, then the
 * Demo/Sim chips and Live/Simulation), so a full sheet stops below both and nothing covers its title. */
export const TOP_GAP_PX = 128;

/** Sheet height in px for a snap point in a viewport `vh` px tall. */
export function snapHeight(snap: Snap, vh: number): number {
  if (snap === "peek") return Math.min(PEEK_PX, vh);
  if (snap === "half") return Math.round(vh * 0.5);
  return Math.max(PEEK_PX, vh - TOP_GAP_PX);
}

/** The snap a drag lands on: a fast flick goes one step in its direction, else the nearest point. `velocity` px/ms,
 * positive = downwards. */
export function snapAfterDrag(height: number, velocity: number, vh: number): Snap {
  const order: Snap[] = ["peek", "half", "full"];
  const heights = order.map((s) => snapHeight(s, vh));
  if (Math.abs(velocity) > 0.5) {
    const above = order.filter((_, i) => heights[i] > height + 8);
    const below = order.filter((_, i) => heights[i] < height - 8);
    if (velocity < 0 && above.length) return above[0];
    if (velocity > 0 && below.length) return below[below.length - 1];
  }
  let best: Snap = "peek";
  let gap = Infinity;
  order.forEach((s, i) => {
    const d = Math.abs(heights[i] - height);
    if (d < gap) {
      gap = d;
      best = s;
    }
  });
  return best;
}

export const nextSnap = (s: Snap): Snap => (s === "peek" ? "half" : s === "half" ? "full" : "peek");
