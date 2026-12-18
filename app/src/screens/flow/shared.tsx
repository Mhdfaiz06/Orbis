// Small pieces the flow screens share, kept out of the Wizard and Preview chunks so the Launch page loads without them.
import { useEffect, useMemo, useState } from "react";

/** "Creating": the planner reports no progress, so the steps light up by elapsed time and say so. */
const CREATE_STEPS = ["Reading your choices", "Finding places", "Planning the days", "Checking rain and closures"];

export function Creating({ onCancel }: { onCancel?: () => void }) {
  const [t0] = useState(() => Date.now());
  const [s, setS] = useState(0);
  useEffect(() => {
    const id = window.setInterval(() => setS(Math.floor((Date.now() - t0) / 1000)), 500);
    return () => window.clearInterval(id);
  }, [t0]);
  const at = s < 1 ? 0 : s < 4 ? 1 : s < 12 ? 2 : 3;
  const steps = useMemo(() => CREATE_STEPS, []);
  return (
    <div className="flow creating" role="dialog" aria-modal="true" aria-labelledby="creating-title" data-testid="creating">
      <main className="flow-body creating-body">
        <h1 className="flow-title" id="creating-title">
          Creating your plan
        </h1>
        <ol className="planning-steps">
          {steps.map((label, i) => (
            <li key={label} className={i < at ? "is-done" : i === at ? "is-now" : ""} aria-current={i === at ? "step" : undefined}>
              <span className="planning-step-dot" aria-hidden="true" />
              {label}
            </li>
          ))}
        </ol>
        <p className="small muted tabular" aria-live="polite">
          {s} s · planning usually takes 5 to 40 seconds
        </p>
        {onCancel && (
          <button type="button" className="button" onClick={onCancel} data-testid="creating-cancel">
            Cancel
          </button>
        )}
      </main>
    </div>
  );
}

export function useLoaded<T>(load: () => Promise<T>, deps: unknown[]): { data: T | null; error: string | null } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    load()
      .then((d) => alive && setData(d))
      .catch((e: unknown) => alive && setError(e instanceof Error ? e.message : "Could not load."));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return { data, error };
}
