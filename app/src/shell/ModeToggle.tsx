// The Live | Simulation pill (docs/webapp/2_DESIGN.md section 6). Top bar: compact. More: a larger card with one
// sentence per mode and the simulator's address and status. Tapping the other segment switches at once (a spinner for
// at least 400 ms, then a toast); the warning banner under the top bar handles an unreachable simulator.
import type { ModeState } from "@shared/types";
import { useAppNow, useModeContext } from "../state/ModeContext";
import { clockLabel } from "@shared/clock";
import { Icon } from "./icons";

const LABEL: Record<ModeState["mode"], string> = { live: "Live", sim: "Simulation" };

export function ModeToggle({ large = false }: { large?: boolean }) {
  const { mode, switching, switchTo } = useModeContext();
  if (!mode) return null;
  const segment = (m: ModeState["mode"]) => {
    const selected = (switching ?? mode) === m;
    return (
      <button
        type="button"
        className={`mode-segment mode-${m}${selected ? " is-selected" : ""}`}
        aria-pressed={selected}
        disabled={!!switching}
        onClick={() => void switchTo(m)}
        data-testid={`mode-${m}`}
      >
        {switching === m ? <span className="spinner spinner-small" aria-hidden="true" /> : <Icon name={m === "live" ? "live" : "flask"} size={16} />}
        <span>{LABEL[m]}</span>
      </button>
    );
  };
  return (
    <div className={`mode-toggle${large ? " mode-toggle-large" : ""}`} role="group" aria-label="Mode" data-testid={large ? "mode-switch" : "mode-toggle"} data-mode={mode}>
      {segment("live")}
      {segment("sim")}
    </div>
  );
}

/** Orange-soft strip under the top bar when the last switch or check needs attention. */
export function ModeWarning() {
  const { warning, recheck, switchTo, mode, switching } = useModeContext();
  if (!warning) return null;
  return (
    <div className="mode-warning" role="alert" data-testid="mode-warning">
      <Icon name="warn" />
      <p>{warning}</p>
      <div className="mode-warning-actions">
        <button type="button" className="button button-small" onClick={() => void recheck()} data-testid="mode-recheck">
          Check again
        </button>
        {mode === "sim" && (
          <button type="button" className="button button-small button-text" disabled={!!switching} onClick={() => void switchTo("live")} data-testid="mode-back-live">
            Switch back to Live
          </button>
        )}
      </div>
    </div>
  );
}

/** "Simulation mode. Time and weather now come from the simulator." for a few seconds after a switch. */
export function ModeToast() {
  const { toast } = useModeContext();
  return (
    <div className="mode-toast-region" role="status" aria-live="polite">
      {toast && (
        <div className="mode-toast" data-testid="mode-toast">
          {toast}
        </div>
      )}
    </div>
  );
}

/** "Live 19:18" / "Sim 19:18": the one clock every time in the app is measured against (hard rule 0). */
export function ClockChip() {
  const { mode } = useModeContext();
  const now = useAppNow(5000);
  const label = clockLabel(mode, now);
  return (
    <span className={`clock-chip clock-${mode === "sim" ? "sim" : "live"}`} data-testid="clock-chip" aria-label={`${mode === "sim" ? "Simulated" : "Local"} time ${label.split(" ")[1]}`}>
      {label}
    </span>
  );
}
