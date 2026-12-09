// Day colours from design/design-tokens.json (docs/webapp/2_DESIGN.md): sage, sage-deep, orange-deep.
const FILL = ["#8B9A6E", "#4B5A36", "#B8420F"];
// Number text on each fill: ink on sage (4.9:1; white would be 3.0), white on sage-deep (8.0:1) and orange-deep (5.4:1).
const TEXT = ["#1F2A1C", "#FFFFFF", "#FFFFFF"];

export function dayColour(day: number): string {
  return FILL[(day - 1) % FILL.length];
}

export function dayTextColour(day: number): string {
  return TEXT[(day - 1) % TEXT.length];
}
