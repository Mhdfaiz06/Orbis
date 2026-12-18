// Spec 15 sections 5.3 and 6.1: when the floating dock shows, and where the mini-map may sit. Pure functions.

export const DOCK_IDLE_MS = 3000;

export interface DockInput {
  /** auto-hide applies (full-screen map or navigation) */
  autoHide: boolean;
  /** ms since the last interaction (tap on the map's empty area, grab pill, drag up, focus) */
  idleMs: number;
  /** the last scroll of the sheet's content went down */
  scrolledDown: boolean;
  /** a text field, menu or modal is open, the sheet is being dragged, or focus is inside the dock */
  pinned: boolean;
}

/** Hidden after 3 s idle where auto-hide applies, or while scrolling down; never while something pins it. */
export function dockVisible(i: DockInput): boolean {
  if (i.pinned) return true;
  if (i.scrolledDown) return false;
  if (i.autoHide && i.idleMs >= DOCK_IDLE_MS) return false;
  return true;
}

/** Scroll direction from two scrollTop values; small moves (< 8 px) keep the last direction. At the top: up. */
export function scrollDirection(prev: number, next: number, last: "up" | "down"): "up" | "down" {
  if (next <= 0) return "up";
  if (Math.abs(next - prev) < 8) return last;
  return next > prev ? "down" : "up";
}

export interface Box {
  width: number;
  height: number;
}

export interface Insets {
  top: number;
  bottom: number;
  left: number;
  right: number;
}

export const PIP_SIZE: Box = { width: 132, height: 176 };
export const PIP_MARGIN = 16;

/** Keep the mini-map fully inside the free area: inside the viewport, below the top bar, above the sheet's top edge. */
export function clampPip(pos: { x: number; y: number }, size: Box, viewport: Box, insets: Insets): { x: number; y: number } {
  const minX = insets.left + PIP_MARGIN;
  const maxX = viewport.width - insets.right - PIP_MARGIN - size.width;
  const minY = insets.top + PIP_MARGIN;
  const maxY = viewport.height - insets.bottom - PIP_MARGIN - size.height;
  return {
    x: Math.round(Math.max(minX, Math.min(Math.max(minX, maxX), pos.x))),
    y: Math.round(Math.max(minY, Math.min(Math.max(minY, maxY), pos.y))),
  };
}

export type Corner = "top-left" | "top-right" | "bottom-left" | "bottom-right";

/** The "Move mini-map" menu: a corner as a position (then clamped like a drag). */
export function cornerPos(corner: Corner, size: Box, viewport: Box, insets: Insets): { x: number; y: number } {
  const left = corner.endsWith("left");
  const top = corner.startsWith("top");
  return clampPip({ x: left ? 0 : viewport.width, y: top ? 0 : viewport.height }, size, viewport, insets);
}
