import type { ConditionFlag } from "@shared/types";
import { flagLabel, flagTone, isEstimate } from "@shared/editor/labels";

/** "estimate" marker for values that are not verified. */
export function Est({ children = "estimate" }: { children?: string }) {
  return <span className="est">{children}</span>;
}

export function FlagBadges({ flags }: { flags: (ConditionFlag | { code: string; source: ConditionFlag["source"] })[] }) {
  if (flags.length === 0) return null;
  return (
    <span className="badges">
      {flags.map((f) => (
        <span key={`${f.code}-${flagLabel(f)}`} className={flagTone(f) === "warn" ? "badge warn" : "badge"}>
          {flagLabel(f)}
          {isEstimate(f.source) && <Est />}
        </span>
      ))}
    </span>
  );
}

export function LockIcon() {
  return (
    <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" focusable="false">
      <rect x="2" y="5.5" width="8" height="5.5" rx="1" fill="none" stroke="currentColor" strokeWidth="1.2" />
      <path d="M4 5.5V4a2 2 0 0 1 4 0v1.5" fill="none" stroke="currentColor" strokeWidth="1.2" />
    </svg>
  );
}

export function GripIcon() {
  return (
    <svg width="10" height="14" viewBox="0 0 10 14" aria-hidden="true" focusable="false">
      {[2, 7, 12].map((y) => (
        <g key={y}>
          <rect x="1" y={y - 1} width="2" height="2" fill="currentColor" />
          <rect x="7" y={y - 1} width="2" height="2" fill="currentColor" />
        </g>
      ))}
    </svg>
  );
}
