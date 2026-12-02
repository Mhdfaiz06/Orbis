import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useRef } from "react";

import { dayColour, dayTextColour } from "@shared/colours";
import { changedDays } from "@shared/editor/diff";
import { categoryLabel, duration, isEstimated } from "@shared/format";
import type { Day, Itinerary, PoiSummary } from "@shared/types";

export interface Ghost {
  lat: number;
  lon: number;
  name: string;
  day: number;
}

interface Props {
  itinerary: Itinerary;
  days: Day[];
  focused: string | null;
  onFocus: (poiId: string) => void;
  /** Diff: the version before the change; its routes for changed days are drawn dashed grey. */
  previous?: Itinerary | null;
  /** A suggestion being hovered: drawn as a hollow marker. */
  ghost?: Ghost | null;
  /** Edit mode: other verified places, each with "Add to day N" in its popup. */
  places?: PoiSummary[];
  onAddToDay?: (poi: PoiSummary, day: number) => void;
}

// --grey-500 (borders and icons only): the old route in a diff.
const OLD_ROUTE = "#7B8587";

function numberIcon(n: number, day: number, focused: boolean): L.DivIcon {
  return L.divIcon({
    className: "",
    html: `<span class="pin${focused ? " pin-focused" : ""}" style="background:${dayColour(day)};color:${dayTextColour(day)}">${n}</span>`,
    iconSize: [24, 24],
    iconAnchor: [12, 12],
    popupAnchor: [0, -14],
  });
}

const POPUP: L.PopupOptions = { keepInView: true, autoPanPadding: [24, 24] };

const START_ICON = L.divIcon({
  className: "",
  html: '<span class="pin pin-start">S</span>',
  iconSize: [24, 24],
  iconAnchor: [12, 12],
  popupAnchor: [0, -14],
});

const PLACE_ICON = L.divIcon({ className: "", html: '<span class="pin-place"></span>', iconSize: [12, 12], iconAnchor: [6, 6], popupAnchor: [0, -8] });
const REMOVED_ICON = L.divIcon({ className: "", html: '<span class="pin-removed"></span>', iconSize: [14, 14], iconAnchor: [7, 7] });

function ghostIcon(day: number): L.DivIcon {
  return L.divIcon({
    className: "",
    html: `<span class="pin pin-ghost" style="border-color:${dayColour(day)}">+</span>`,
    iconSize: [24, 24],
    iconAnchor: [12, 12],
  });
}

export function MapView({ itinerary, days, focused, onFocus, previous = null, ghost = null, places, onAddToDay }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);
  const placeLayer = useRef<L.LayerGroup | null>(null);
  const ghostLayer = useRef<L.LayerGroup | null>(null);
  const markers = useRef(new Map<string, L.Marker>());
  const addToDay = useRef(onAddToDay);
  addToDay.current = onAddToDay;

  useEffect(() => {
    if (!host.current) return;

    const m = L.map(host.current, { zoomControl: true, attributionControl: true });
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 18,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(m);
    // Plain-text prefix (Leaflet's default adds a coloured flag icon).
    m.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');
    map.current = m;
    placeLayer.current = L.layerGroup().addTo(m);
    layer.current = L.layerGroup().addTo(m);
    ghostLayer.current = L.layerGroup().addTo(m);

    return () => {
      m.remove();
      map.current = null;
    };
  }, []);

  // Redraw routes and markers when the visible days change; fit to them.
  useEffect(() => {
    const m = map.current;
    const group = layer.current;

    if (!m || !group) return;

    group.clearLayers();
    markers.current.clear();
    const bounds = L.latLngBounds([]);

    if (itinerary.start) {
      const start = L.marker([itinerary.start.lat, itinerary.start.lon], { icon: START_ICON, keyboard: true })
        .bindPopup("<strong>Start</strong><br>Munnar town", POPUP)
        .addTo(group);
      bounds.extend(start.getLatLng());
    }

    // Diff: old routes of the changed days, under the new ones, plus removed stops.
    if (previous) {
      const changed = changedDays(previous, itinerary);
      const now = new Set(itinerary.days.flatMap((d) => d.visits.map((v) => v.poi_id)));
      for (const day of previous.days) {
        if (!changed.has(day.day) || !days.some((d) => d.day === day.day)) continue;
        if (day.route && day.route.geometry.coordinates.length > 1) {
          const old = L.polyline(
            day.route.geometry.coordinates.map(([lon, lat]) => [lat, lon] as [number, number]),
            { color: OLD_ROUTE, weight: 3, opacity: 0.9, dashArray: "6 6", interactive: true },
          )
            .bindTooltip(`Day ${day.day}: route before the change`, { sticky: true })
            .addTo(group);
          bounds.extend(old.getBounds());
        }
        for (const visit of day.visits) {
          if (now.has(visit.poi_id)) continue;
          L.marker([visit.lat, visit.lon], { icon: REMOVED_ICON, title: `${visit.name} (removed)`, keyboard: false })
            .bindTooltip(`Removed: ${escapeHtml(visit.name)}`)
            .addTo(group);
        }
      }
    }

    for (const day of days) {
      const colour = dayColour(day.day);

      if (day.route && day.route.geometry.coordinates.length > 1) {
        const estimated = isEstimated(day.route.source);
        const line = L.polyline(
          day.route.geometry.coordinates.map(([lon, lat]) => [lat, lon] as [number, number]),
          { color: colour, weight: estimated ? 3 : 4, opacity: 0.9, dashArray: estimated ? "6 6" : undefined },
        ).addTo(group);

        if (estimated) {
          line.bindTooltip(`Day ${day.day}: estimated route`, { sticky: true });
        }

        bounds.extend(line.getBounds());
      }

      day.visits.forEach((visit, index) => {
        const marker = L.marker([visit.lat, visit.lon], {
          icon: numberIcon(index + 1, day.day, focused === visit.poi_id),
          title: visit.name,
          keyboard: true,
          zIndexOffset: focused === visit.poi_id ? 1000 : 0,
        })
          .bindPopup(
            `<strong>${escapeHtml(visit.name)}</strong><br>Day ${day.day}, stop ${index + 1}<br>` +
              `<span class="num">Arrive ${visit.arrival}, stay ${duration(visit.stay_minutes)}</span>`,
            POPUP,
          )
          .on("click", () => onFocus(visit.poi_id))
          .addTo(group);
        markers.current.set(visit.poi_id, marker);
        bounds.extend(marker.getLatLng());
      });
    }

    if (bounds.isValid()) {
      // Instant, so a popup opened right after a tab change is not pushed off screen.
      m.fitBounds(bounds, { padding: [32, 32], animate: false });
    }
    // Redraw only when the days shown change; focus is handled below.
  }, [itinerary, days, previous]);

  // Edit mode: other places as small grey squares; the popup offers "Add to day N".
  useEffect(() => {
    const group = placeLayer.current;
    if (!group) return;
    group.clearLayers();
    if (!places) return;
    const inTrip = new Set(itinerary.days.flatMap((d) => d.visits.map((v) => v.poi_id)));

    for (const poi of places) {
      if (inTrip.has(poi.poi_id) || poi.lat === undefined || poi.lon === undefined) continue;
      const buttons = itinerary.days
        .map((d) => `<button type="button" class="secondary small-btn" data-day="${d.day}">Add to day ${d.day}</button>`)
        .join("");
      const marker = L.marker([poi.lat, poi.lon], { icon: PLACE_ICON, title: poi.name, keyboard: true })
        .bindPopup(
          `<strong>${escapeHtml(poi.name)}</strong><br><span class="muted">${escapeHtml(categoryLabel(poi.category))}</span>` +
            `<div class="popup-actions">${buttons}</div>`,
          POPUP,
        )
        .addTo(group);
      marker.on("popupopen", (e) => {
        const element = (e as L.PopupEvent).popup.getElement();
        element?.querySelectorAll<HTMLButtonElement>("button[data-day]").forEach((button) => {
          button.onclick = () => {
            marker.closePopup();
            addToDay.current?.(poi, Number(button.dataset.day));
          };
        });
      });
    }
  }, [places, itinerary]);

  // Ghost marker for a hovered suggestion (no refit, so the map does not jump).
  useEffect(() => {
    const group = ghostLayer.current;
    if (!group) return;
    group.clearLayers();
    if (ghost) {
      L.marker([ghost.lat, ghost.lon], { icon: ghostIcon(ghost.day), title: ghost.name, keyboard: false, zIndexOffset: 2000 })
        .bindTooltip(`${escapeHtml(ghost.name)} (suggestion)`, { permanent: true, direction: "top", offset: [0, -14] })
        .addTo(group);
    }
  }, [ghost]);

  // Focus: restyle markers and open the focused one's popup.
  useEffect(() => {
    for (const day of days) {
      day.visits.forEach((visit, index) => {
        markers.current.get(visit.poi_id)?.setIcon(numberIcon(index + 1, day.day, focused === visit.poi_id));
      });
    }

    const marker = focused ? markers.current.get(focused) : undefined;

    if (marker && map.current) {
      marker.setZIndexOffset(1000);

      // Move only when the marker is off screen, without animation, so the
      // popup's own auto-pan keeps it fully visible.
      if (!map.current.getBounds().contains(marker.getLatLng())) {
        map.current.setView(marker.getLatLng(), map.current.getZoom(), { animate: false });
      }

      marker.openPopup();
    }
  }, [focused, days]);

  // Leaflet needs a size recalculation when the panel layout changes (phone width).
  useEffect(() => {
    const m = map.current;
    if (!m || !host.current) return;
    const observer = new ResizeObserver(() => m.invalidateSize());
    observer.observe(host.current);
    return () => observer.disconnect();
  }, []);

  return <div ref={host} className="map" role="region" aria-label="Map of the route" />;
}

function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] as string);
}
