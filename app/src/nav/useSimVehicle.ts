// Simulation (spec 8): where the simulated vehicle is, for the "you are here" dot on the map home. Polled every 2 s
// (the panel or the long-press moves it; within 2 s the dot follows). Null in Live or when there is no vehicle.
import { useEffect, useState } from "react";
import type { SimulatorApi } from "@shared/simulatorApi";
import type { NavPosition } from "./useNavigation";

export const SIM_DOT_POLL_MS = 1500;

export function useSimVehicle(simulator: SimulatorApi | null): NavPosition | null {
  const [pos, setPos] = useState<NavPosition | null>(null);
  useEffect(() => {
    if (!simulator) {
      setPos(null);
      return;
    }
    let stopped = false;
    const tick = async () => {
      try {
        const v = await simulator.vehicle();
        if (!stopped) setPos(v ? { lat: v.position.lat, lon: v.position.lon, heading: v.position.heading ?? null } : null);
      } catch {
        if (!stopped) setPos(null); // no vehicle (404) or the simulator is away
      }
    };
    void tick();
    const t = window.setInterval(() => void tick(), SIM_DOT_POLL_MS);
    return () => {
      stopped = true;
      window.clearInterval(t);
    };
  }, [simulator]);
  return pos;
}
