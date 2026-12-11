// Leaflet map of one day: numbered stops in the day colour, the road route (or straight lines when the plan has no
// geometry) and the start point. Same OpenStreetMap tiles as the console.
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useRef } from "react";
import { tokens } from "@shared/tokens";
import type { Day, Itinerary } from "@shared/types";

interface Props {
  itinerary: Itinerary;
  day: Day;
  /** Changes when the panel is resized, so Leaflet can redraw at the new size. */
  size: string;
}

const escapeHtml = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

export default function TripMap({ itinerary, day, size }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);

  useEffect(() => {
    if (!host.current) return;
    const m = L.map(host.current, { zoomControl: true, attributionControl: true });
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 18,
      crossOrigin: true, // CORS tiles (OSM allows it), so the service worker can cache them without opaque-size padding
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(m);
    m.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');
    layer.current = L.layerGroup().addTo(m);
    map.current = m;
    return () => {
      m.stop(); // a zoom or pan still running when the map is hidden would throw inside Leaflet
      m.remove();
      map.current = null;
    };
  }, []);

  useEffect(() => {
    const m = map.current;
    const group = layer.current;
    if (!m || !group) return;
    group.clearLayers();
    const bounds = L.latLngBounds([]);
    const colour = tokens.color.teal; // teal route on a navy casing (app/design.md 1.5)

    if (itinerary.start) {
      const start = L.marker([itinerary.start.lat, itinerary.start.lon], {
        icon: L.divIcon({ className: "map-pin map-pin-start", html: "S", iconSize: [26, 26] }),
        title: "Start",
      }).addTo(group);
      bounds.extend(start.getLatLng());
    }

    const line: [number, number][] =
      day.route && day.route.geometry.coordinates.length > 1
        ? day.route.geometry.coordinates.map(([lon, lat]) => [lat, lon])
        : [...(itinerary.start ? [[itinerary.start.lat, itinerary.start.lon] as [number, number]] : []), ...day.visits.map((v) => [v.lat, v.lon] as [number, number])];
    if (line.length > 1) {
      L.polyline(line, { color: tokens.color.navy, weight: 8, opacity: 0.9, dashArray: day.route ? undefined : "6 6" }).addTo(group);
      const route = L.polyline(line, { color: colour, weight: 6, opacity: 0.95, dashArray: day.route ? undefined : "6 6" }).addTo(group);
      bounds.extend(route.getBounds());
    }

    day.visits.forEach((v, i) => {
      const marker = L.marker([v.lat, v.lon], {
        icon: L.divIcon({
          className: "map-pin",
          html: `<span>${i + 1}</span>`, // navy disc, cream number, sage ring (CSS)
          iconSize: [28, 28],
        }),
        title: `${i + 1}. ${v.name}`,
        keyboard: true,
      })
        .bindPopup(`<strong>${i + 1}. ${escapeHtml(v.name)}</strong><br>${v.arrival}–${v.departure}`)
        .addTo(group);
      bounds.extend(marker.getLatLng());
    });

    // No animation: the panel can be hidden or resized at any moment.
    if (bounds.isValid()) m.fitBounds(bounds, { padding: [24, 24], maxZoom: 14, animate: false });
    else m.setView([10.0889, 77.0595], 11, { animate: false });
  }, [itinerary, day]);

  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const timer = window.setTimeout(() => m.invalidateSize({ animate: false }), 220); // after the CSS height transition
    return () => window.clearTimeout(timer);
  }, [size]);

  return <div ref={host} className="trip-map" data-testid="trip-map" aria-label={`Map of day ${day.day}`} role="region" />;
}
