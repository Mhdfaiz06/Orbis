// Text of the mode chip on every screen: "Live" or "Simulation" from GET /api/mode when the server has the mode
// feature (hidden until the answer arrives, so it never shows a wrong word first); "Demo" in mock mode without it;
// nothing otherwise. In mock mode the mode text gets " · demo".
import type { ModeState } from "@shared/types";

export function modeLabel(mode: ModeState["mode"] | null, modeCapable: boolean, mock: boolean): string | null {
  if (modeCapable) {
    if (!mode) return null;
    const text = mode === "live" ? "Live" : "Simulation";
    return mock ? `${text} · demo` : text;
  }
  return mock ? "Demo" : null;
}
