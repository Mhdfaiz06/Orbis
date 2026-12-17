import { parseColour, softenColour, softenStyle } from "../mapStyle";
import { tokens } from "../tokens";
import { equal, ok, test } from "./harness";

const PAGE = tokens.color.page;
const o = { toward: PAGE, mix: 0.28, saturation: 0.6, iconOpacity: 0.55 };

function sat(c: string): number {
  const [r, g, b] = parseColour(c)!;
  const max = Math.max(r, g, b) / 255;
  const min = Math.min(r, g, b) / 255;
  return max === 0 ? 0 : (max - min) / max;
}

test("mapStyle: parses hex, short hex, rgb(a) and hsl(a); junk is null", () => {
  equal(parseColour("#fff"), [255, 255, 255, 1], "short hex");
  equal(parseColour("#00ff0080")!.slice(0, 3), [0, 255, 0], "8-digit hex");
  equal(parseColour("rgba(10, 20, 30, 0.5)"), [10, 20, 30, 0.5], "rgba");
  equal(parseColour("hsl(0, 100%, 50%)")!.map(Math.round), [255, 0, 0, 1], "hsl red");
  equal(parseColour("green-ish"), null, "not a colour");
});

test("mapStyle: a softened green is less saturated and keeps its alpha; non-colours pass through", () => {
  const park = "#c8eab0";
  const soft = softenColour(park, o);
  ok(sat(soft) < sat(park), `${soft} should be less saturated than ${park}`);
  ok(/^rgba\(.*, 0\.4\)$/.test(softenColour("rgba(0, 128, 0, 0.4)", o)), "alpha kept");
  equal(softenColour("Noto Sans Regular", o), "Noto Sans Regular", "fonts untouched");
});

test("mapStyle: fills, lines and expressions soften; labels keep colour; POI icons dim; input not changed", () => {
  type Layer = { id: string; type: string; paint?: Record<string, unknown>; layout?: Record<string, unknown> };
  const style: { version: number; layers: Layer[] } = {
    version: 8,
    layers: [
      { id: "park", type: "fill", paint: { "fill-color": "#d8e8c8" } },
      { id: "water", type: "fill", paint: { "fill-color": ["interpolate", ["linear"], ["zoom"], 5, "#a0c8f0", 12, "hsl(210, 67%, 85%)"] } },
      { id: "road", type: "line", paint: { "line-color": { stops: [[6, "#fea"], [14, "#fc8"]] }, "line-width": 2 } },
      { id: "place_label", type: "symbol", layout: { "text-field": "{name}" }, paint: { "text-color": "#333", "text-halo-color": "#fff" } },
      { id: "poi_r1", type: "symbol", layout: { "icon-image": "{class}" }, paint: {} },
    ],
  };
  const before = JSON.stringify(style);
  const out = softenStyle(style, { toward: PAGE });
  equal(JSON.stringify(style), before, "input unchanged");
  ok(out.layers[0].paint!["fill-color"] !== "#d8e8c8", "park softened");
  const water = out.layers[1].paint!["fill-color"] as unknown[];
  ok(String(water[4]).startsWith("rgb(") && String(water[6]).startsWith("rgb("), "expression colours softened");
  equal(water[2], ["zoom"], "expression structure kept");
  const road = out.layers[2].paint!["line-color"] as { stops: [number, string][] };
  ok(road.stops[0][1].startsWith("rgb(") && road.stops[0][0] === 6, "legacy stops softened");
  equal(out.layers[2].paint!["line-width"], 2, "widths untouched");
  equal(out.layers[3].paint, { "text-color": "#333", "text-halo-color": "#fff" }, "labels untouched");
  equal(out.layers[4].paint!["icon-opacity"], 0.55, "poi icons dimmed");
});
