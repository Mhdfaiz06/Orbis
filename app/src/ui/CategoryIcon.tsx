// A small stroke icon per place category (app/design.md 5: "thumbnail or category icon"). The place data has no
// photographs, so stop cards show the kind of place instead. Same line style as shell/icons.tsx; decorative only.
import type { ReactNode } from "react";

const PATHS: Record<string, ReactNode> = {
  historical: <path d="M4 20h16M6 20V10M10 20V10M14 20V10M18 20V10M3 10l9-6 9 6z" />,
  nature: <path d="M3 19l6-9 4 5 3-4 5 8zM9 10V6" />,
  religious: <path d="M12 3v4M10 5h4M6 21v-8l6-4 6 4v8zM10 21v-4h4v4" />,
  museum: <path d="M4 9h16L12 4zM6 9v9M10 9v9M14 9v9M18 9v9M3 20h18" />,
  adventure: <path d="M4 20l6-12 3 5 2-3 5 10zM14 6l2-3 2 3" />,
  wildlife: <path d="M7 8a2 2 0 1 0 0-.1M17 8a2 2 0 1 0 0-.1M5 13a2 2 0 1 0 0-.1M19 13a2 2 0 1 0 0-.1M12 12c-3 0-5 3-5 5s2 3 5 3 5-1 5-3-2-5-5-5z" />,
  shopping: <path d="M5 8h14l-1 12H6zM9 8V6a3 3 0 0 1 6 0v2" />,
  viewpoint: <path d="M2 12s4-6 10-6 10 6 10 6-4 6-10 6S2 12 2 12zM12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z" />,
  beach: <path d="M3 18c2 0 2-1.5 4.5-1.5S10 18 12 18s2-1.5 4.5-1.5S19 18 21 18M12 14V4M12 4c-4 0-7 3-7 6h14c0-3-3-6-7-6z" />,
  leisure: <path d="M12 3a5 5 0 0 0-5 5c0 3 2 5 5 5s5-2 5-5a5 5 0 0 0-5-5zM12 13v8M8 21h8" />,
};

export function CategoryIcon({ category, size = 16 }: { category: string; size?: number }) {
  const path = PATHS[category];
  if (!path) return null;
  return (
    <svg className="category-icon" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {path}
    </svg>
  );
}
