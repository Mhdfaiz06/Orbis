// Brand and illustrations (docs/webapp/2_DESIGN.md sections 3 and 5): inline SVG only, in the five brand colours
// (sage, cream, beige, grey, one orange accent) plus ink. No photos, nothing to download.
import type { ReactNode } from "react";

const SAGE = "#8B9A6E";
const SAGE_DEEP = "#4B5A36";
const SAGE_SOFT = "#E4E9D8";
const BEIGE = "#EAE2D6";
const LINE = "#DDD3C4";
const ORANGE = "#FF5A22";
const INK = "#1F2A1C";
const WHITE = "#FFFFFF";

/** The mark: a sage ring (the orbit) with an orange dot on it (the traveller). `animated` draws the ring and runs
 * the dot once around (the splash). */
export function LogoMark({ size = 28, animated = false }: { size?: number; animated?: boolean }) {
  return (
    <svg className={`logo-mark${animated ? " is-animated" : ""}`} width={size} height={size} viewBox="0 0 48 48" aria-hidden="true" focusable="false">
      <circle className="logo-ring" cx="24" cy="24" r="17" fill="none" stroke={SAGE} strokeWidth="5" pathLength={100} />
      <g className="logo-dot-orbit">
        <circle className="logo-dot" cx="24" cy="7" r="5.5" fill={ORANGE} stroke="#F7F2EB" strokeWidth="2" />
      </g>
    </svg>
  );
}

export function Wordmark({ size = 28 }: { size?: number }) {
  return (
    <span className="wordmark">
      <LogoMark size={size} />
      <span>Orbis</span>
    </span>
  );
}

type Art = "map" | "chips" | "route" | "swap" | "trip" | "group" | "error" | "hills";

/** Small flat illustrations for empty states, onboarding and the welcome page. */
export function Illustration({ name, width = 160 }: { name: Art; width?: number }) {
  const height = name === "hills" ? Math.round(width * 0.28) : Math.round(width * 0.62);
  return (
    <svg className={`illustration illustration-${name}`} width={width} height={height} viewBox={name === "hills" ? "0 0 400 112" : "0 0 160 100"} preserveAspectRatio={name === "hills" ? "none" : undefined} aria-hidden="true" focusable="false">
      {ART[name]}
    </svg>
  );
}

const ART: Record<Art, ReactNode> = {
  map: (
    <>
      <rect x="18" y="14" width="124" height="74" rx="10" fill={BEIGE} />
      <path d="M18 60c26-14 44 8 70-6s34-26 54-18" fill="none" stroke={SAGE_SOFT} strokeWidth="14" strokeLinecap="round" />
      <path d="M34 72c18-20 40-4 58-22s22-20 36-22" fill="none" stroke={SAGE} strokeWidth="3" strokeDasharray="2 7" strokeLinecap="round" />
      <path d="M118 16c-9 0-15 7-15 15 0 11 15 25 15 25s15-14 15-25c0-8-6-15-15-15z" fill={ORANGE} />
      <circle cx="118" cy="31" r="5.5" fill={WHITE} />
    </>
  ),
  chips: (
    <>
      <rect x="14" y="20" width="56" height="20" rx="10" fill={SAGE} />
      <path d="M24 30l4 4 7-8" fill="none" stroke={INK} strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
      <rect x="40" y="26" width="22" height="4" rx="2" fill={INK} opacity="0.55" />
      <rect x="78" y="20" width="64" height="20" rx="10" fill={BEIGE} />
      <rect x="14" y="48" width="74" height="20" rx="10" fill={BEIGE} />
      <rect x="96" y="48" width="46" height="20" rx="10" fill={SAGE_SOFT} />
      <path d="M98 88l40-40 8 8-40 40h-8z" fill={ORANGE} transform="translate(-10 -10) scale(.9)" />
      <path d="M126 46l10 10" stroke={INK} strokeWidth="2" transform="translate(-10 -10) scale(.9)" />
    </>
  ),
  route: (
    <>
      <rect x="10" y="12" width="140" height="78" rx="12" fill={BEIGE} />
      <path d="M10 70c30-8 46 10 74-4s42-30 66-22" fill="none" stroke={SAGE_SOFT} strokeWidth="18" />
      <path d="M30 74C52 40 72 64 88 46s30-22 44-26" fill="none" stroke={SAGE_DEEP} strokeWidth="3.5" strokeLinecap="round" />
      {[
        [30, 74, "1"],
        [88, 46, "2"],
        [132, 20, "3"],
      ].map(([x, y, n]) => (
        <g key={n as string}>
          <circle cx={x as number} cy={y as number} r="9" fill={n === "2" ? ORANGE : SAGE} stroke={WHITE} strokeWidth="2" />
          <text x={x as number} y={(y as number) + 4} textAnchor="middle" fontSize="10" fontWeight="700" fill={INK} fontFamily="Inter, sans-serif">
            {n}
          </text>
        </g>
      ))}
    </>
  ),
  swap: (
    <>
      <path d="M38 42a14 14 0 1 1 3-27 18 18 0 0 1 34 6 11 11 0 0 1-2 21z" fill={LINE} />
      <path d="M44 50l-4 9M56 50l-4 9M68 50l-4 9" stroke={SAGE} strokeWidth="3" strokeLinecap="round" />
      <rect x="70" y="40" width="78" height="48" rx="10" fill={WHITE} stroke={LINE} />
      <rect x="80" y="50" width="44" height="6" rx="3" fill={INK} opacity="0.7" />
      <rect x="80" y="62" width="58" height="5" rx="2.5" fill={SAGE_SOFT} />
      <rect x="80" y="72" width="30" height="10" rx="5" fill={ORANGE} />
      <rect x="114" y="72" width="26" height="10" rx="5" fill={SAGE_SOFT} />
    </>
  ),
  trip: (
    <>
      <circle cx="80" cy="50" r="34" fill={BEIGE} />
      <circle cx="80" cy="50" r="22" fill="none" stroke={SAGE} strokeWidth="5" />
      <circle cx="80" cy="28" r="6" fill={ORANGE} stroke={WHITE} strokeWidth="2" />
      <path d="M80 50l10-6" stroke={INK} strokeWidth="3" strokeLinecap="round" />
    </>
  ),
  group: (
    <>
      {[
        [52, SAGE],
        [80, SAGE_SOFT],
        [108, BEIGE],
      ].map(([x, fill]) => (
        <g key={x as number}>
          <circle cx={x as number} cy="40" r="14" fill={fill as string} stroke={WHITE} strokeWidth="3" />
          <rect x={(x as number) - 18} y="60" width="36" height="22" rx="11" fill={fill as string} />
        </g>
      ))}
      <circle cx="80" cy="40" r="4" fill={ORANGE} />
    </>
  ),
  error: (
    <>
      <circle cx="80" cy="50" r="34" fill={BEIGE} />
      <path d="M62 66l18-34 18 34z" fill="none" stroke={SAGE_DEEP} strokeWidth="4" strokeLinejoin="round" />
      <path d="M80 46v8" stroke={ORANGE} strokeWidth="4" strokeLinecap="round" />
      <circle cx="80" cy="60" r="2.5" fill={ORANGE} />
    </>
  ),
  hills: (
    <>
      <path d="M0 80c60-40 110-46 170-20s120 10 230-34v86H0z" fill={BEIGE} />
      <path d="M0 96c80-34 150-30 220-8s120 6 180-16v40H0z" fill={SAGE_SOFT} />
      <path d="M40 112c30-30 40-50 52-50s20 26 36 50" fill={SAGE} opacity="0.6" />
    </>
  ),
};

/** Placeholder blocks while something loads (beige shimmer); `label` is read to screen readers. */
export function Skeleton({ label, lines = 3, cards = 0 }: { label: string; lines?: number; cards?: number }) {
  return (
    <div className="skeleton-wrap" role="status" aria-live="polite" data-testid="skeleton">
      <span className="sr-only">{label}</span>
      {Array.from({ length: cards }, (_, i) => (
        <div key={`c${i}`} className="skeleton skeleton-card" />
      ))}
      {Array.from({ length: lines }, (_, i) => (
        <div key={`l${i}`} className="skeleton skeleton-line" style={{ width: `${92 - i * 14}%` }} />
      ))}
    </div>
  );
}
