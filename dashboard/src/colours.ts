// Day colours: the same values as --teal-dark, --ink and --teal in styles.css (docs/DESIGN.md).
const FILL = ["#2B7A78", "#17252A", "#3AAFA9"];
// Number text on each fill; day 3 is light, so its text is ink.
const TEXT = ["#FEFFFF", "#FEFFFF", "#17252A"];

export function dayColour(day: number): string {
  return FILL[(day - 1) % FILL.length];
}

export function dayTextColour(day: number): string {
  return TEXT[(day - 1) % TEXT.length];
}
