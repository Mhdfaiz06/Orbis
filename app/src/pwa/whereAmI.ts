// "Where is the traveller now" for hard rule 0 (a trip today starts here; "Replan from here" rebuilds from here):
// the simulator traveller in Simulation, one GPS fix in Live. Null when unknown; never throws. In Live it may ask for
// location permission, so call it from a button press only.
import type { SimulatorApi } from "@shared/simulatorApi";
import { currentFix } from "./geolocation";

export async function whereAmI(
  mode: "live" | "sim" | null,
  simulator: SimulatorApi | null,
  itineraryId?: string,
): Promise<{ lat: number; lon: number } | null> {
  if (mode === "sim") {
    if (!simulator) return null;
    try {
      const travellers = (await simulator.state()).travellers;
      const mine = travellers.find((t) => t.itinerary_id === itineraryId && t.position) ?? travellers.find((t) => t.position);
      return mine?.position ? { lat: mine.position.lat, lon: mine.position.lon } : null;
    } catch {
      return null;
    }
  }
  const fix = await currentFix();
  return fix ? { lat: fix.lat, lon: fix.lon } : null;
}
