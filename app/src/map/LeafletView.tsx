// Leaflet implementation of MapView, the fallback when WebGL (MapLibre) is not available or ?map=leaflet: raster
// OpenStreetMap tiles, north-up (no tilt); in navigation the arrow shows the heading and the map follows the traveller.
import { tokens } from "@shared/tokens";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useRef } from "react";
import { DEFAULT_CENTRE, lineOf, type MapViewProps } from "./types";

const escapeHtml = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

const ARROW =
  '<svg viewBox="0 0 40 40" width="40" height="40" aria-hidden="true"><circle cx="20" cy="20" r="17" class="map-me-halo"/>' +
  '<path d="M20 7 L30 31 L20 25 L10 31 Z" class="map-me-arrow"/></svg>';

export default function LeafletView(props: MapViewProps) {
  const host = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);
  const me = useRef<L.Marker | null>(null);
  const userPanned = useRef(false);
  const latest = useRef(props);
  latest.current = props;

  useEffect(() => {
    if (!host.current) return;
    const m = L.map(host.current, { zoomControl: false, attributionControl: true });
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      crossOrigin: true,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(m);
    m.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');
    layer.current = L.layerGroup().addTo(m);
    m.on("contextmenu", (e: L.LeafletMouseEvent) => latest.current.onLongPress?.(e.latlng.lat, e.latlng.lng)); // also a touch long-press
    m.on("dragstart", () => {
      if (latest.current.mode !== "navigate") return;
      userPanned.current = true;
      latest.current.onUserPan?.();
    });
    map.current = m;
    const ro = new ResizeObserver(() => m.invalidateSize({ animate: false }));
    ro.observe(host.current);
    return () => {
      ro.disconnect();
      m.stop();
      m.remove();
      map.current = null;
    };
  }, []);

  useEffect(() => {
    const m = map.current;
    const group = layer.current;
    if (!m || !group) return;
    group.clearLayers();
    const { line, estimated } = lineOf(props);
    for (const c of props.circles ?? []) {
      L.circle([c.lat, c.lon], { radius: c.radius_m, color: c.colour, weight: 2, fillOpacity: 0.18 }).bindTooltip(c.label).addTo(group);
    }
    if (props.passed && props.passed.length > 1) {
      L.polyline(props.passed.map(([lon, lat]) => [lat, lon] as [number, number]), { color: tokens.color.muted, weight: 6, opacity: 0.7 }).addTo(group);
    }
    if (line.length > 1) {
      L.polyline(line.map(([lon, lat]) => [lat, lon] as [number, number]), { color: tokens.color.navy, weight: 8, opacity: 0.9, dashArray: estimated ? "6 6" : undefined }).addTo(group);
      L.polyline(line.map(([lon, lat]) => [lat, lon] as [number, number]), { color: props.colour, weight: 6, opacity: 0.95, dashArray: estimated ? "6 6" : undefined }).addTo(group);
    }
    if (props.start) {
      L.marker([props.start.lat, props.start.lon], { icon: L.divIcon({ className: "map-pin map-pin-start", html: "<span>S</span>", iconSize: [26, 26] }), title: "Start" }).addTo(group);
    }
    for (const s of props.stops) {
      const style = ""; // navy disc, cream number, sage ring (app/design.md 6, styled in CSS)
      const marker = L.marker([s.lat, s.lon], {
        icon: L.divIcon({ className: `map-pin${s.done ? " is-done" : ""}${s.active ? " is-active" : ""}${s.changed ? " is-changed" : ""}`, html: `<span style="${style}" data-testid="map-stop">${escapeHtml(s.label)}</span>`, iconSize: [28, 28] }),
        title: s.title,
        keyboard: true,
      }).addTo(group);
      marker.on("click", () => latest.current.onStopClick?.(s.id));
    }
  }, [props.route, props.passed, props.stops, props.start, props.colour, props.textColour, props.circles]);

  useEffect(() => {
    const m = map.current;
    if (!m || props.mode !== "overview") return;
    userPanned.current = false;
    const { line } = lineOf(props);
    const bounds = L.latLngBounds([]);
    line.forEach(([lon, lat]) => bounds.extend([lat, lon]));
    props.stops.forEach((s) => bounds.extend([s.lat, s.lon]));
    const pad = props.padding;
    if (bounds.isValid()) m.fitBounds(bounds, { paddingTopLeft: [pad.left + 24, pad.top + 24], paddingBottomRight: [pad.right + 24, pad.bottom + 24], maxZoom: 14, animate: false });
    else m.setView([DEFAULT_CENTRE.lat, DEFAULT_CENTRE.lon], 11, { animate: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.fitKey, props.mode, props.padding.bottom, props.padding.left]);

  useEffect(() => {
    userPanned.current = false;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.recenterKey]);

  useEffect(() => {
    const m = map.current;
    const pos = props.position;
    if (!m) return;
    if (!pos) {
      me.current?.remove();
      me.current = null;
      return;
    }
    const heading = pos.heading ?? null;
    const html = `<div class="map-me${heading !== null ? " has-heading" : ""}" data-testid="map-me" style="transform: rotate(${heading ?? 0}deg)">${ARROW}</div>`;
    if (!me.current) me.current = L.marker([pos.lat, pos.lon], { icon: L.divIcon({ className: "map-me-wrap", html, iconSize: [40, 40] }), interactive: false }).addTo(m);
    else {
      me.current.setLatLng([pos.lat, pos.lon]);
      me.current.setIcon(L.divIcon({ className: "map-me-wrap", html, iconSize: [40, 40] }));
    }
    if (props.mode === "navigate" && !userPanned.current) {
      m.setView([pos.lat, pos.lon], Math.max(m.getZoom(), 16), { animate: !props.reducedMotion, duration: (props.followMs ?? 1000) / 1000 });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.position?.lat, props.position?.lon, props.position?.heading, props.mode, props.recenterKey]);

  return <div ref={host} className="map-view map-view-leaflet" data-testid="trip-map" data-map="leaflet" role="region" aria-label={props.label} />;
}
