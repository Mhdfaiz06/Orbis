// MapLibre GL implementation of MapView: vector tiles, smooth camera, bearing and pitch for navigation. The route is a
// GeoJSON line (remaining part in the route colour, driven part grey), stops are numbered HTML pins, the traveller is
// an arrow that rotates with the heading and glides between position updates.
import { tokens } from "@shared/tokens";
import maplibregl, { type GeoJSONSource, type Map as MlMap, type Marker } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { useEffect, useRef } from "react";
import { RASTER_STYLE, STYLE_TIMEOUT_MS, vectorStyleOptions, vectorStyleUrl } from "./style";
import { currentTheme, useTheme } from "../shell/theme";
import { DEFAULT_CENTRE, lineOf, type LonLat, type MapViewProps } from "./types";

const NAV_ZOOM = 17;
const NAV_PITCH = 50;

const emptyLine = (coords: LonLat[]): GeoJSON.Feature<GeoJSON.LineString> => ({
  type: "Feature",
  properties: {},
  geometry: { type: "LineString", coordinates: coords.length > 1 ? coords : [] },
});

function pin(className: string, text: string, colour?: string, textColour?: string): HTMLElement {
  const el = document.createElement("div");
  el.className = className;
  const inner = document.createElement("span");
  inner.textContent = text;
  if (colour) inner.style.background = colour;
  if (textColour) inner.style.color = textColour;
  el.appendChild(inner);
  return el;
}

function arrow(): HTMLElement {
  const el = document.createElement("div");
  el.className = "map-me";
  el.setAttribute("data-testid", "map-me");
  el.innerHTML =
    '<svg viewBox="0 0 40 40" width="40" height="40" aria-hidden="true"><circle cx="20" cy="20" r="17" class="map-me-halo"/>' +
    '<path d="M20 7 L30 31 L20 25 L10 31 Z" class="map-me-arrow"/></svg>';
  return el;
}

/** Shortest turn from `from` to `to` in degrees (-180..180], so 350 -> 10 turns 20, not 340. */
export function turnBetween(from: number, to: number): number {
  return ((((to - from) % 360) + 540) % 360) - 180;
}

export default function MapLibreView(props: MapViewProps) {
  const host = useRef<HTMLDivElement>(null);
  const map = useRef<MlMap | null>(null);
  const ready = useRef(false);
  const markers = useRef<Marker[]>([]);
  const me = useRef<Marker | null>(null);
  const meEl = useRef<HTMLElement | null>(null);
  const glide = useRef<number | null>(null);
  const shown = useRef<{ lat: number; lon: number; heading: number } | null>(null);
  const userPanned = useRef(false);
  const theme = useTheme();
  const shownTheme = useRef(theme);
  const latest = useRef(props);
  latest.current = props;

  // create once
  useEffect(() => {
    if (!host.current) return;
    const m = new maplibregl.Map({
      container: host.current,
      center: [DEFAULT_CENTRE.lon, DEFAULT_CENTRE.lat],
      zoom: 11,
      attributionControl: { compact: true },
      fadeDuration: latest.current.reducedMotion ? 0 : 300,
    });
    map.current = m;
    // set here, not in the constructor: only setStyle() takes transformStyle (the softened light base)
    m.setStyle(vectorStyleUrl(currentTheme()), vectorStyleOptions(currentTheme()));
    let fellBack = false;
    const fallBack = (why: string) => {
      if (fellBack || ready.current) return;
      fellBack = true;
      console.warn(`Map style unavailable (${why}); using OpenStreetMap raster tiles.`);
      m.setStyle(RASTER_STYLE);
    };
    const timer = window.setTimeout(() => fallBack("timeout"), STYLE_TIMEOUT_MS);
    m.on("error", (e) => {
      if (!ready.current) fallBack(e.error?.message ?? "error");
    });
    m.on("style.load", () => {
      window.clearTimeout(timer);
      addLayers(m, latest.current.colour);
      ready.current = true;
      draw();
      fit(true);
    });
    const onUser = (e: { originalEvent?: unknown }) => {
      if (!e.originalEvent || latest.current.mode !== "navigate") return;
      userPanned.current = true;
      latest.current.onUserPan?.();
    };
    // right-click, or a 600 ms press without moving (touch): a point for "Set simulated location here"
    m.on("contextmenu", (e) => latest.current.onLongPress?.(e.lngLat.lat, e.lngLat.lng));
    let press: number | undefined;
    m.on("touchstart", (e) => {
      if (e.originalEvent.touches.length !== 1) return;
      const at = e.lngLat;
      press = window.setTimeout(() => latest.current.onLongPress?.(at.lat, at.lng), 600);
    });
    const cancel = () => window.clearTimeout(press);
    m.on("touchend", cancel);
    m.on("touchmove", cancel);
    m.on("dragstart", cancel);
    m.on("dragstart", onUser);
    m.on("rotatestart", onUser);
    m.on("zoomstart", onUser);
    const ro = new ResizeObserver(() => m.resize());
    ro.observe(host.current);
    return () => {
      window.clearTimeout(timer);
      ro.disconnect();
      if (glide.current) cancelAnimationFrame(glide.current);
      m.remove();
      map.current = null;
      ready.current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function draw() {
    const m = map.current;
    if (!m || !ready.current) return;
    const p = latest.current;
    const { line, estimated } = lineOf(p);
    (m.getSource("route") as GeoJSONSource | undefined)?.setData(emptyLine(line));
    (m.getSource("passed") as GeoJSONSource | undefined)?.setData(emptyLine(p.passed ?? []));
    (m.getSource("circles") as GeoJSONSource | undefined)?.setData(circlesData(p.circles));
    if (m.getLayer("route-line")) {
      m.setPaintProperty("route-line", "line-color", p.colour);
      m.setPaintProperty("route-line", "line-dasharray", estimated ? [2, 2] : [1, 0]);
    }
    markers.current.forEach((mk) => mk.remove());
    markers.current = [];
    if (p.start) {
      const el = pin("map-pin map-pin-start", "S");
      el.title = "Start";
      markers.current.push(new maplibregl.Marker({ element: el }).setLngLat([p.start.lon, p.start.lat]).addTo(m));
    }
    for (const s of p.stops) {
      // navy disc, cream number, sage ring; done = sage; next = orange ring (app/design.md 6, styled in home.css)
      const el = pin(`map-pin${s.done ? " is-done" : ""}${s.active ? " is-active" : ""}${s.changed ? " is-changed" : ""}`, s.label);
      el.title = s.title;
      el.setAttribute("role", "button");
      el.setAttribute("aria-label", s.title);
      el.tabIndex = 0;
      el.dataset.testid = "map-stop";
      const open = () => latest.current.onStopClick?.(s.id);
      el.addEventListener("click", open);
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") open();
      });
      markers.current.push(new maplibregl.Marker({ element: el }).setLngLat([s.lon, s.lat]).addTo(m));
    }
  }

  function fit(instant = false) {
    const m = map.current;
    if (!m || !ready.current) return;
    const p = latest.current;
    if (p.mode === "navigate") return;
    const { line } = lineOf(p);
    const pts: LonLat[] = [...line, ...p.stops.map((s) => [s.lon, s.lat] as LonLat)];
    m.easeTo({ pitch: 0, bearing: 0, duration: 0 });
    if (pts.length === 0) return m.jumpTo({ center: [DEFAULT_CENTRE.lon, DEFAULT_CENTRE.lat], zoom: 11 });
    const b = new maplibregl.LngLatBounds(pts[0], pts[0]);
    pts.forEach((c) => b.extend(c));
    m.fitBounds(b, { padding: safePadding(m, p), maxZoom: 14, duration: instant || p.reducedMotion ? 0 : 600 });
  }

  // light or dark base map (app/design.md 6): a new style; "style.load" puts the route, stops and circles back
  useEffect(() => {
    const m = map.current;
    if (!m || shownTheme.current === theme) return;
    shownTheme.current = theme;
    if (ready.current) m.setStyle(vectorStyleUrl(theme), vectorStyleOptions(theme));
  }, [theme]);

  // route, stops, colours
  useEffect(draw, [props.route, props.passed, props.stops, props.start, props.colour, props.textColour, props.circles]);
  // a faster clock widens the view a little (spec 8): the next turns stay on screen
  useEffect(() => {
    const m = map.current;
    if (!m || props.mode !== "navigate" || userPanned.current) return;
    m.easeTo({ zoom: NAV_ZOOM - (props.zoomOut ?? 0), duration: props.reducedMotion ? 0 : 600 });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.zoomOut]);

  // a swapped route fades in (camera and arrow stay as they are)
  useEffect(() => {
    const m = map.current;
    if (!m || !ready.current || !m.getLayer("route-line") || !props.routeKey) return;
    const ms = props.reducedMotion ? 0 : 450;
    m.setPaintProperty("route-line", "line-opacity-transition", { duration: 0, delay: 0 });
    m.setPaintProperty("route-line", "line-opacity", 0.15);
    const t = window.setTimeout(() => {
      m.setPaintProperty("route-line", "line-opacity-transition", { duration: ms, delay: 0 });
      m.setPaintProperty("route-line", "line-opacity", 1);
    }, 30);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.routeKey]);

  // overview camera
  useEffect(() => {
    if (props.mode === "overview") {
      userPanned.current = false;
      fit();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.fitKey, props.mode, props.padding.bottom, props.padding.left]);
  // recenter in navigation
  useEffect(() => {
    userPanned.current = false;
    follow(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.recenterKey]);

  // the traveller: glide the arrow from where it is shown to the new fix over followMs (no jumping)
  useEffect(() => {
    const m = map.current;
    const pos = props.position;
    if (!m) return;
    if (!pos) {
      me.current?.remove();
      me.current = null;
      shown.current = null;
      return;
    }
    if (!me.current) {
      meEl.current = arrow();
      me.current = new maplibregl.Marker({ element: meEl.current, rotationAlignment: "map", pitchAlignment: "map" }).setLngLat([pos.lon, pos.lat]).addTo(m);
    }
    const from = shown.current ?? { lat: pos.lat, lon: pos.lon, heading: pos.heading ?? 0 };
    const to = { lat: pos.lat, lon: pos.lon, heading: pos.heading ?? from.heading };
    const turn = turnBetween(from.heading, to.heading);
    const ms = props.reducedMotion ? 0 : Math.max(0, (props.followMs ?? 1000) - 50);
    if (meEl.current) meEl.current.classList.toggle("has-heading", pos.heading !== null && pos.heading !== undefined);
    if (glide.current) cancelAnimationFrame(glide.current);
    const t0 = performance.now();
    const step = (now: number) => {
      const k = ms === 0 ? 1 : Math.min(1, (now - t0) / ms);
      const cur = { lat: from.lat + (to.lat - from.lat) * k, lon: from.lon + (to.lon - from.lon) * k, heading: from.heading + turn * k };
      shown.current = cur;
      me.current?.setLngLat([cur.lon, cur.lat]).setRotation(cur.heading);
      if (k < 1) glide.current = requestAnimationFrame(step);
      else glide.current = null;
    };
    glide.current = requestAnimationFrame(step);
    follow(false, to, ms);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.position?.lat, props.position?.lon, props.position?.heading]);

  function follow(force: boolean, target?: { lat: number; lon: number; heading: number }, ms?: number) {
    const m = map.current;
    const p = latest.current;
    if (!m || p.mode !== "navigate" || !p.position) return;
    if (userPanned.current && !force) return;
    const t = target ?? { lat: p.position.lat, lon: p.position.lon, heading: p.position.heading ?? m.getBearing() };
    m.easeTo({
      center: [t.lon, t.lat],
      bearing: t.heading,
      pitch: p.reducedMotion ? 0 : NAV_PITCH,
      zoom: force ? NAV_ZOOM - (p.zoomOut ?? 0) : Math.max(m.getZoom(), 15 - (p.zoomOut ?? 0)),
      padding: { ...safePadding(m, p), top: Math.round(m.getContainer().clientHeight * 0.35) },
      duration: p.reducedMotion ? 0 : ms ?? 800,
      easing: (x) => x,
    });
  }

  return <div ref={host} className="map-view map-view-gl" data-testid="trip-map" data-map="maplibre" role="region" aria-label={props.label} />;
}

/** Padding that never exceeds the map (MapLibre ignores a fit whose padding is larger than the canvas). */
function safePadding(m: MlMap, p: MapViewProps) {
  const c = m.getContainer();
  const w = c.clientWidth;
  const h = c.clientHeight;
  const top = Math.min(p.padding.top + 24, h * 0.4);
  const bottom = Math.min(p.padding.bottom + 24, h - top - 80);
  const left = Math.min(p.padding.left + 24, w * 0.6);
  const right = Math.min(p.padding.right + 24, w - left - 80);
  return { top: Math.max(0, top), bottom: Math.max(0, bottom), left: Math.max(0, left), right: Math.max(0, right) };
}

function circlePolygon(lon: number, lat: number, r: number): LonLat[] {
  const out: LonLat[] = [];
  for (let i = 0; i <= 48; i += 1) {
    const a = (i / 48) * 2 * Math.PI;
    out.push([lon + (r * Math.cos(a)) / (111320 * Math.cos((lat * Math.PI) / 180)), lat + (r * Math.sin(a)) / 110540]);
  }
  return out;
}

function circlesData(circles: MapViewProps["circles"]): GeoJSON.FeatureCollection {
  return {
    type: "FeatureCollection",
    features: (circles ?? []).map((c) => ({ type: "Feature", properties: { colour: c.colour, label: c.label }, geometry: { type: "Polygon", coordinates: [circlePolygon(c.lon, c.lat, c.radius_m)] } })),
  };
}

function addLayers(m: MlMap, colour: string) {
  if (!m.getSource("circles")) m.addSource("circles", { type: "geojson", data: circlesData([]) });
  if (!m.getLayer("circles-fill")) m.addLayer({ id: "circles-fill", type: "fill", source: "circles", paint: { "fill-color": ["get", "colour"], "fill-opacity": 0.18 } });
  if (!m.getLayer("circles-line")) m.addLayer({ id: "circles-line", type: "line", source: "circles", paint: { "line-color": ["get", "colour"], "line-width": 2, "line-opacity": 0.7 } });
  if (!m.getSource("route")) m.addSource("route", { type: "geojson", data: emptyLine([]) });
  if (!m.getSource("passed")) m.addSource("passed", { type: "geojson", data: emptyLine([]) });
  const layout = { "line-join": "round", "line-cap": "round" } as const;
  if (!m.getLayer("route-casing"))
    m.addLayer({ id: "route-casing", type: "line", source: "route", layout, paint: { "line-color": tokens.color.navy, "line-width": 8, "line-opacity": 0.9 } });
  if (!m.getLayer("route-line"))
    m.addLayer({ id: "route-line", type: "line", source: "route", layout, paint: { "line-color": colour, "line-width": 6 } });
  if (!m.getLayer("passed-line"))
    m.addLayer({ id: "passed-line", type: "line", source: "passed", layout, paint: { "line-color": tokens.color.muted, "line-width": 6, "line-opacity": 0.7 } });
}
