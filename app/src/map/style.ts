// Map styles. Vector: OpenFreeMap "positron" (light) or "fiord" (dark) (free, no key, OpenStreetMap data; attribution shown), or any style URL in
// VITE_MAP_STYLE_URL (e.g. a MapTiler style with its key: the key lives in .env, never in the code). If the vector
// style does not load, MapLibre falls back to plain OpenStreetMap raster tiles.
import type { StyleSpecification } from "maplibre-gl";

// app/design.md 6: a muted, desaturated base so the teal route and the markers are the loudest things: OpenFreeMap
// "positron" in light, "fiord" (navy) in dark. VITE_MAP_STYLE_URL / VITE_MAP_STYLE_URL_DARK override them.
export const OPENFREEMAP_STYLE = "https://tiles.openfreemap.org/styles/positron";
export const OPENFREEMAP_STYLE_DARK = "https://tiles.openfreemap.org/styles/fiord";

export function vectorStyleUrl(theme: "light" | "dark" = "light"): string {
  const env = import.meta.env as Record<string, string | undefined>;
  const configured = (theme === "dark" ? env.VITE_MAP_STYLE_URL_DARK : env.VITE_MAP_STYLE_URL)?.trim();
  return configured || (theme === "dark" ? OPENFREEMAP_STYLE_DARK : OPENFREEMAP_STYLE);
}

export const RASTER_STYLE: StyleSpecification = {
  version: 8,
  sources: {
    osm: {
      type: "raster",
      tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
      tileSize: 256,
      maxzoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    },
  },
  layers: [{ id: "osm", type: "raster", source: "osm" }],
};

/** How long the vector style may take before the raster fallback is used. */
export const STYLE_TIMEOUT_MS = 8000;

/** WebGL is required by MapLibre; without it the app uses Leaflet (north-up, raster). `?map=leaflet` forces it. */
export function canUseMapLibre(search: string = typeof window === "undefined" ? "" : window.location.search): boolean {
  if (new URLSearchParams(search).get("map") === "leaflet") return false;
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch {
    return false;
  }
}
