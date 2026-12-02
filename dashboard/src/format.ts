import type { Day, RouteSource } from "@shared/types";

export function toMinutes(hhmm: string): number {
  const [h, m] = hhmm.split(":").map(Number);
  return h * 60 + m;
}

export function fromMinutes(total: number): string {
  const h = Math.floor(total / 60);
  const m = total % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

/** 45 -> "45 min", 135 -> "2 h 15 min". */
export function duration(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}

const inr = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });

export function rupees(value: number): string {
  return `₹${inr.format(value)}`;
}

export function km(value: number): string {
  return `${value < 10 ? value.toFixed(1) : Math.round(value)} km`;
}

export function dayVisitMinutes(day: Day): number {
  return day.visits.reduce((sum, v) => sum + v.stay_minutes, 0);
}

export function isEstimated(source: RouteSource | undefined): boolean {
  return source === "straight_line" || source === "haversine" || source === "haversine_fallback";
}

export function routingLabel(source: RouteSource | undefined): string {
  switch (source) {
    case "osrm":
      return "OSRM";
    case "cache":
      return "OSRM, cached";
    case "haversine":
    case "haversine_fallback":
    case "straight_line":
      return "Estimated";
    default:
      return "Unknown";
  }
}

const CATEGORY_LABELS: Record<string, string> = {
  historical: "Heritage",
  nature: "Nature",
  religious: "Place of worship",
  museum: "Museum",
  adventure: "Adventure",
  wildlife: "Wildlife",
  shopping: "Market",
  viewpoint: "Viewpoint",
  beach: "Beach",
  leisure: "Park",
};

export function categoryLabel(category: string): string {
  return CATEGORY_LABELS[category] ?? category;
}

export function longDate(iso: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
}
