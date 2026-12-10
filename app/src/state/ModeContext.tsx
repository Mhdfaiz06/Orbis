// Live / Simulation for the whole app (docs/webapp/2_DESIGN.md section 6, decision C2 in 1_INTEGRATION_AND_BUILD.md).
// One place holds GET /api/mode, the switch (POST /api/mode, at least 400 ms of spinner, a toast after), the warning
// when the simulator cannot be reached, and, in Simulation, a client for the simulator service at sim_public_url plus
// its clock (polled, so a clock moved in the simulator's own panel shows here too).
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiError } from "@shared/runtimeApi";
import type { SimClockState, SimulatorApi } from "@shared/simulatorApi";
import type { FeatureName, ModeState } from "@shared/types";
import { runtime } from "../services";
import { usePoll } from "../shell/usePoll";
import { appNow } from "@shared/clock";

export const MIN_SWITCH_MS = 400;
export const MODE_POLL_MS = 15000;
export const SIM_CLOCK_POLL_MS = 3000;
const TOAST_MS = 4000;

export interface ModeContextValue {
  /** The server has the mode switch. */
  available: boolean;
  state: ModeState | null;
  mode: ModeState["mode"] | null;
  switching: ModeState["mode"] | null;
  /** Plain words when the last switch or check needs attention (simulator unreachable, or the switch failed). */
  warning: string | null;
  toast: string | null;
  switchTo(next: ModeState["mode"]): Promise<void>;
  /** Ask the server again (the banner's "Check again"). */
  recheck(): Promise<void>;
  /** The simulator client, when the server has `sim` (or demo) and the mode is Simulation. */
  simulator: SimulatorApi | null;
  /** The simulator's clock as last read, and when (ms since epoch), for a smoothly running display. */
  simClock: { clock: SimClockState; syncedAt: number } | null;
  setSimClock(clock: SimClockState): void;
}

const ModeContext = createContext<ModeContextValue | null>(null);

const SWITCHED: Record<ModeState["mode"], string> = {
  sim: "Simulation mode. Time and weather now come from the simulator.",
  live: "Live mode. Real time, live weather and your phone's position.",
};

export function ModeProvider({ features, mock, children }: { features: Record<FeatureName, boolean>; mock: boolean; children: ReactNode }) {
  const available = features.mode;
  const [state, setState] = useState<ModeState | null>(null);
  const [switching, setSwitching] = useState<ModeState["mode"] | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [simClock, setSimClockState] = useState<{ clock: SimClockState; syncedAt: number } | null>(null);
  const toastTimer = useRef<number | undefined>(undefined);

  const show = useCallback((text: string) => {
    window.clearTimeout(toastTimer.current);
    setToast(text);
    toastTimer.current = window.setTimeout(() => setToast(null), TOAST_MS);
  }, []);

  useEffect(() => () => window.clearTimeout(toastTimer.current), []);

  const accept = useCallback((next: ModeState) => {
    setState(next);
    if (next.mode === "sim" && next.sim_reachable === false) {
      const where = next.sim_public_url || next.sim_url || "its address";
      setWarning(`The simulator is not reachable at ${where}. Checks are paused until it is.`);
    } else {
      setWarning(null);
    }
  }, []);

  const load = useCallback(async () => {
    if (!available) return;
    try {
      accept(await runtime.getMode());
    } catch (e) {
      console.warn(`Mode unavailable: ${e instanceof Error ? e.message : String(e)}`);
    }
  }, [available, accept]);

  useEffect(() => {
    if (!available) setState(null);
    else void load();
  }, [available, load]);

  // Keep the mode fresh (another device or the panel may switch it); faster is not needed, switching is rare.
  usePoll(load, MODE_POLL_MS, available);

  const switchTo = useCallback(
    async (next: ModeState["mode"]) => {
      if (switching || state?.mode === next) return;
      setSwitching(next);
      const started = Date.now();
      try {
        const answer = await runtime.setMode({ mode: next });
        const left = MIN_SWITCH_MS - (Date.now() - started);
        if (left > 0) await new Promise((r) => window.setTimeout(r, left));
        accept(answer);
        setSimClockState(null);
        show(SWITCHED[answer.mode]);
      } catch (e) {
        setWarning(e instanceof ApiError ? e.message : "The mode could not be changed. Try again.");
      } finally {
        setSwitching(null);
      }
    },
    [switching, state?.mode, accept, show],
  );

  const sim = state?.mode === "sim" && (features.sim || mock);
  const simUrl = state?.sim_public_url || state?.sim_url || "";
  const simulator = useMemo(() => (sim ? runtime.simulator(simUrl) : null), [sim, simUrl]);

  const setSimClock = useCallback((clock: SimClockState) => setSimClockState({ clock, syncedAt: Date.now() }), []);

  usePoll(
    async () => {
      if (!simulator) return;
      const now = await simulator.state();
      setSimClock(now.clock);
    },
    SIM_CLOCK_POLL_MS,
    !!simulator,
    simUrl,
  );

  const value: ModeContextValue = {
    available,
    state,
    mode: state?.mode ?? null,
    switching,
    warning,
    toast,
    switchTo,
    recheck: load,
    simulator,
    simClock: sim ? simClock : null,
    setSimClock,
  };

  return <ModeContext.Provider value={value}>{children}</ModeContext.Provider>;
}

export function useModeContext(): ModeContextValue {
  const value = useContext(ModeContext);
  if (!value) throw new Error("useModeContext needs <ModeProvider>.");
  return value;
}

/** The app's clock (hard rule 0): simulator time in Simulation, Kerala time in Live, as "YYYY-MM-DDTHH:MM:SS".
 * Re-renders every `tickMs`. */
export function useAppNow(tickMs = 1000): string {
  const { mode, simClock } = useModeContext();
  const [ms, setMs] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setMs(Date.now()), tickMs);
    return () => window.clearInterval(id);
  }, [tickMs]);
  return appNow(mode, simClock, ms);
}

/** Read the app clock once, outside render (event handlers). */
export function useAppNowReader(): () => string {
  const { mode, simClock } = useModeContext();
  return useCallback(() => appNow(mode, simClock, Date.now()), [mode, simClock]);
}
