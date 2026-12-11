// MapView's contract (docs/webapp/5_MAPS_UX_PROMPT.md "Map library"): the map library sits behind these props, so
// MapLibre GL (vector, bearing, pitch) and Leaflet (raster fallback) are swappable.

/** [lon, lat] like GeoJSON. */
export type LonLat = [number, number];

export interface MapStop {
  id: string;
  lat: number;
  lon: number;
  /** Text in the pin ("1", "2", ...). */
  label: string;
  /** Tooltip / accessible name ("1. Eravikulam National Park, 09:30-11:00"). */
  title: string;
  done?: boolean;
  /** The stop being driven to (navigation) or opened in the sheet. */
  active?: boolean;
  /** Changed by a change just applied: a teal ring with one pulse for 10 s (app/design.md 5). */
  changed?: boolean;
}

export interface MapPosition {
  lat: number;
  lon: number;
  /** Degrees clockwise from north; null when unknown (the dot has no arrow then). */
  heading?: number | null;
}

export interface MapPadding {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

export interface MapViewProps {
  /** The day's road route, or null (then straight dashed lines between `start` and the stops). */
  route: LonLat[] | null;
  /** Navigation: the part already driven (drawn grey); the rest of `route` is drawn in the route colour. */
  passed?: LonLat[] | null;
  stops: MapStop[];
  start?: { lat: number; lon: number } | null;
  colour: string;
  textColour: string;
  position?: MapPosition | null;
  /** overview: fit the day; navigate: follow `position`, heading-up, tilted. */
  mode: "overview" | "navigate";
  /** Screen space covered by floating UI (the sheet), so fitting and following keep the route visible. */
  padding: MapPadding;
  /** The overview camera refits when this changes (day, plan version). */
  fitKey: string;
  /** Navigation: zoom levels out from the close-up (higher clock speeds see further ahead). */
  zoomOut?: number;
  /** Bumps when the route is swapped (a reroute): the new line fades in. */
  routeKey?: number;
  /** Navigation: re-follow the traveller after the user panned away (bump to recenter). */
  recenterKey?: number;
  /** Navigation: the user moved the map by hand (show the Recenter button). */
  onUserPan?: () => void;
  onStopClick?: (id: string) => void;
  /** Conditions near the trip (alerts): translucent circles. */
  circles?: { id: string; lat: number; lon: number; radius_m: number; colour: string; label: string }[];
  /** Long-press (touch) or right-click on the map: a point (Simulation: "Set simulated location here"). */
  onLongPress?: (lat: number, lon: number) => void;
  /** Milliseconds between position updates; the arrow and camera animate over it (no jumps). */
  followMs?: number;
  reducedMotion?: boolean;
  label: string;
}

export const DEFAULT_CENTRE = { lat: 10.0889, lon: 77.0595 }; // Munnar town

/** The straight-line stand-in when the plan has no road geometry. */
export function lineOf(props: Pick<MapViewProps, "route" | "start" | "stops">): { line: LonLat[]; estimated: boolean } {
  if (props.route && props.route.length > 1) return { line: props.route, estimated: false };
  const pts: LonLat[] = [...(props.start ? [[props.start.lon, props.start.lat] as LonLat] : []), ...props.stops.map((s) => [s.lon, s.lat] as LonLat)];
  return { line: pts, estimated: true };
}
