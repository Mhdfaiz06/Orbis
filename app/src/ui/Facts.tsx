// A row of short facts ("16 stops", "3 days", "4 h 43 min driving") set apart by space and a hairline, never joined
// with middle dots (Hallmark 63, app/design.md "fewer repeated facts, strong hierarchy").
import type { ReactNode } from "react";

export function Facts({ items, className, "data-testid": testId }: { items: (ReactNode | false | null | undefined)[]; className?: string; "data-testid"?: string }) {
  const shown = items.filter((x) => x !== false && x !== null && x !== undefined && x !== "");
  return (
    <ul className={`facts-row${className ? ` ${className}` : ""}`} data-testid={testId}>
      {shown.map((x, i) => (
        <li key={i}>{x}</li>
      ))}
    </ul>
  );
}
