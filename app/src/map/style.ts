// Map styles. Vector: OpenFreeMap "liberty" (free, no key, OpenStreetMap data; attribution shown), or any style URL in
// VITE_MAP_STYLE_URL (e.g. a MapTiler style with its key: the key lives in .env, never in the code). If the vector
// style does not load, MapLibre falls back to plain OpenStreetMap raster tiles.
import type { StyleSpecification } from "maplibre-gl";

export const OPENFREEMAP_STYLE = "https://tiles.openfreemap.org/styles/liberty";

export function vectorStyleUrl(): string {
  const configured = (import.meta.env.VITE_MAP_STYLE_URL as string | undefined)?.trim();
  return configured || OPENFREEMAP_STYLE;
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
