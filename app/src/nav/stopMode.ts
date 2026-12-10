// "At each stop" in Simulation (spec 9): Ask me (default: wait for Next), Follow the plan (leave at the planned
// time), Quick (leave after 5 simulated minutes). Remembered on this device.
import { useState } from "react";
import type { StopMode } from "@shared/navigation";

const KEY = "orbis.sim.stopMode";
export const STOP_MODES: { value: StopMode; label: string }[] = [
  { value: "ask", label: "Ask me" },
  { value: "plan", label: "Follow the plan" },
  { value: "quick", label: "Quick (5 min)" },
];

export function useStopMode(): [StopMode, (m: StopMode) => void] {
  const [mode, setMode] = useState<StopMode>(() => {
    try {
      const v = localStorage.getItem(KEY);
      return v === "plan" || v === "quick" ? v : "ask";
    } catch {
      return "ask";
    }
  });
  const set = (m: StopMode) => {
    setMode(m);
    try {
      localStorage.setItem(KEY, m);
    } catch {
      /* storage blocked: the choice lasts for this page */
    }
  };
  return [mode, set];
}
