// Softened base map (app/design.md 6): OpenFreeMap "liberty" keeps its detail (parks, forest, tea estates, water,
// buildings), but every fill and line colour loses part of its saturation and is mixed toward the page cream, so the
// teal route and the stop markers stay the loudest things. Labels keep their colours (legibility); point-of-interest
// icons are dimmed so they do not compete with the trip's own markers.
// Pure functions over a MapLibre style JSON: no MapLibre import, unit-tested in shared/tests/mapStyle.test.ts.

export interface SoftenOptions {
  /** Colour every base colour is mixed toward (the page token). */
  toward: string;
  /** 0..1: share of `toward` in the result. */
  mix: number;
  /** 0..1: saturation kept. */
  saturation: number;
  /** Opacity for point-of-interest icons. */
  iconOpacity: number;
}

export const SOFTEN_DEFAULTS: Omit<SoftenOptions, "toward"> = { mix: 0.28, saturation: 0.6, iconOpacity: 0.55 };

/** Paint properties whose colours are softened. Text and halo colours are left as they are. */
const SOFTENED_PAINT = new Set([
  "background-color",
  "fill-color",
  "fill-outline-color",
  "fill-extrusion-color",
  "line-color",
  "circle-color",
]);

type Rgba = [number, number, number, number];

export function parseColour(s: string): Rgba | null {
  const t = s.trim().toLowerCase();
  const hex = /^#([0-9a-f]{3,8})$/.exec(t);
  if (hex) {
    let h = hex[1];
    if (h.length === 3 || h.length === 4) h = [...h].map((c) => c + c).join("");
    if (h.length !== 6 && h.length !== 8) return null;
    const n = (i: number) => parseInt(h.slice(i, i + 2), 16);
    return [n(0), n(2), n(4), h.length === 8 ? n(6) / 255 : 1];
  }
  const fn = /^(rgba?|hsla?)\(([^)]*)\)$/.exec(t);
  if (!fn) return null;
  const parts = fn[2].split(/[\s,/]+/).filter(Boolean);
  if (parts.length < 3) return null;
  const num = (p: string) => parseFloat(p);
  const alpha = parts[3] === undefined ? 1 : parts[3].endsWith("%") ? num(parts[3]) / 100 : num(parts[3]);
  if (fn[1].startsWith("rgb")) {
    const ch = (p: string) => (p.endsWith("%") ? (num(p) * 255) / 100 : num(p));
    const v: Rgba = [ch(parts[0]), ch(parts[1]), ch(parts[2]), alpha];
    return v.some((x) => Number.isNaN(x)) ? null : v;
  }
  const [r, g, b] = hslToRgb(num(parts[0]), num(parts[1]) / 100, num(parts[2]) / 100);
  return [r, g, b, alpha].some((x) => Number.isNaN(x)) ? null : [r, g, b, alpha];
}

function hslToRgb(h: number, s: number, l: number): [number, number, number] {
  const hue = (((h % 360) + 360) % 360) / 360;
  if (s === 0) return [l * 255, l * 255, l * 255];
  const q = l < 0.5 ? l * (1 + s) : l + s - l * s;
  const p = 2 * l - q;
  const f = (t: number) => {
    const x = t < 0 ? t + 1 : t > 1 ? t - 1 : t;
    if (x < 1 / 6) return p + (q - p) * 6 * x;
    if (x < 1 / 2) return q;
    if (x < 2 / 3) return p + (q - p) * (2 / 3 - x) * 6;
    return p;
  };
  return [f(hue + 1 / 3) * 255, f(hue) * 255, f(hue - 1 / 3) * 255];
}

function rgbToHsl(r: number, g: number, b: number): [number, number, number] {
  const [R, G, B] = [r / 255, g / 255, b / 255];
  const max = Math.max(R, G, B);
  const min = Math.min(R, G, B);
  const l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  const h = max === R ? (G - B) / d + (G < B ? 6 : 0) : max === G ? (B - R) / d + 2 : (R - G) / d + 4;
  return [h * 60, s, l];
}

/** One colour: saturation scaled, then mixed toward `toward`. Unparseable strings come back unchanged. */
export function softenColour(colour: string, o: SoftenOptions): string {
  const c = parseColour(colour);
  const to = parseColour(o.toward);
  if (!c || !to) return colour;
  const [h, s, l] = rgbToHsl(c[0], c[1], c[2]);
  const [r, g, b] = hslToRgb(h, s * o.saturation, l);
  const m = (a: number, z: number) => Math.round(a * (1 - o.mix) + z * o.mix);
  const out = [m(r, to[0]), m(g, to[1]), m(b, to[2])];
  return c[3] >= 1 ? `rgb(${out.join(", ")})` : `rgba(${out.join(", ")}, ${+c[3].toFixed(3)})`;
}

/** Softens every colour string inside a paint value (plain colour, stops, or an expression). */
function softenValue(v: unknown, o: SoftenOptions): unknown {
  if (typeof v === "string") return softenColour(v, o);
  if (Array.isArray(v)) return v.map((x) => softenValue(x, o));
  if (v && typeof v === "object") {
    const obj = v as Record<string, unknown>;
    if (Array.isArray(obj.stops)) {
      return { ...obj, stops: (obj.stops as unknown[]).map((st) => (Array.isArray(st) ? [st[0], softenValue(st[1], o)] : st)) };
    }
    if (typeof obj.default === "string") return { ...obj, default: softenColour(obj.default, o) };
  }
  return v;
}

interface LayerLike {
  id: string;
  type: string;
  paint?: Record<string, unknown>;
  layout?: Record<string, unknown>;
}

/** A softened copy of a MapLibre style (the input is not changed). */
export function softenStyle<S extends { layers: LayerLike[] }>(style: S, options: Partial<SoftenOptions> & { toward: string }): S {
  const o: SoftenOptions = { ...SOFTEN_DEFAULTS, ...options };
  const layers = style.layers.map((layer) => {
    const paint: Record<string, unknown> = { ...(layer.paint ?? {}) };
    for (const key of Object.keys(paint)) if (SOFTENED_PAINT.has(key)) paint[key] = softenValue(paint[key], o);
    if (layer.type === "symbol" && /^poi/.test(layer.id) && layer.layout?.["icon-image"] !== undefined) {
      paint["icon-opacity"] = o.iconOpacity;
    }
    return { ...layer, paint };
  });
  return { ...style, layers };
}
