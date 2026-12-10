// Maneuver arrows for the navigation banner (one SVG, rotated or swapped by kind). Decorative: the text says it.
const PATHS: Record<string, string> = {
  straight: "M12 21V4M6 10l6-6 6 6",
  left: "M18 21v-7a4 4 0 0 0-4-4H5M10 5l-5 5 5 5",
  right: "M6 21v-7a4 4 0 0 1 4-4h9M14 5l5 5-5 5",
  "slight-left": "M15 21v-6L7 7M7 13V7h6",
  "slight-right": "M9 21v-6l8-8M17 13V7h-6",
  "sharp-left": "M17 21V8L6 17M6 10v7h7",
  "sharp-right": "M7 21V8l11 9M18 10v7h-7",
  uturn: "M8 21V9a5 5 0 0 1 10 0v5M14 11l4 4 4-4",
  roundabout: "M12 21v-5M12 16a4 4 0 1 1 4-4M16 8v4h-4",
  depart: "M12 21V4M6 10l6-6 6 6",
  arrive: "M12 2a6 6 0 0 0-6 6c0 4.5 6 11 6 11s6-6.5 6-11a6 6 0 0 0-6-6zM12 10.5a2.5 2.5 0 1 1 0-5 2.5 2.5 0 0 1 0 5z",
};

export default function Maneuver({ kind, size = 40 }: { kind: string; size?: number }) {
  return (
    <svg className="maneuver" viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth={2.2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" data-kind={kind}>
      <path d={PATHS[kind] ?? PATHS.straight} />
    </svg>
  );
}
