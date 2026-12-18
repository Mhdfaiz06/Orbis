// Spec 15 U23: axe on every new screen (Launch, the six wizard steps, the preview, the map home with the mini-map,
// the full-screen map) at 375 x 812 against a dev server (BASE, default http://localhost:5174) with ?mock=1. Fails on
// a serious or critical violation; prints the moderate and minor ones for the report.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium } from "playwright";
import { makeRunner } from "./helpers.mjs";

const require = createRequire(import.meta.url);
const AXE = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const BASE = process.env.BASE ?? "http://localhost:5174";
const browser = await chromium.launch();
const { check, summary } = makeRunner(browser);
const minor = [];

async function axe(page, where) {
  await page.waitForTimeout(450); // let the step slide-in (240 ms, opacity) finish: mid-fade colours are not the real ones
  await page.addScriptTag({ content: AXE });
  const result = await page.evaluate(async () => {
    // eslint-disable-next-line no-undef
    const r = await axe.run(document, { resultTypes: ["violations"] });
    return r.violations.map((v) => ({ id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.slice(0, 3).map((n) => n.target.join(" ")) }));
  });
  const bad = result.filter((v) => v.impact === "serious" || v.impact === "critical");
  for (const v of result.filter((x) => !bad.includes(x))) minor.push(`${where}: ${v.impact} ${v.id} (${v.help}) ${v.nodes.join(", ")}`);
  assert.deepEqual(bad.map((v) => `${v.impact} ${v.id}: ${v.help} at ${v.nodes.join(", ")}`), [], `${where}: serious or critical axe violations`);
}

for (const theme of ["light", "dark"]) {
  await check(`axe: Launch, wizard, preview, map (${theme})`, async (page) => {
    await page.addInitScript((t) => { try { localStorage.setItem("orbis.theme", t); } catch { /* blocked */ } }, theme);
    await page.goto(`${BASE}/?mock=1#/`);
    if (theme === "dark") await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));
    await page.getByTestId("launch").waitFor();
    await axe(page, `launch ${theme}`);
    await page.getByTestId("plan-a-trip").click();
    await page.getByTestId("region-munnar").click();
    for (const step of ["where", "who", "days", "interests", "pace", "extras"]) {
      await page.locator(`[data-testid="wizard"][data-step="${step}"]`).waitFor();
      await axe(page, `wizard ${step} ${theme}`);
      await page.getByTestId("wizard-next").click();
    }
    await page.getByTestId("timeline").waitFor({ timeout: 30000 });
    await axe(page, `preview ${theme}`);
    await page.getByTestId("proceed").click();
    await page.getByTestId("map-home").waitFor();
    await page.getByTestId("sheet-handle").click();
    await page.getByTestId("pip").waitFor();
    await axe(page, `map with mini-map ${theme}`);
    await page.getByTestId("pip-expand").click();
    await page.getByTestId("back-to-details").waitFor();
    await axe(page, `full-screen map ${theme}`);
  }, { viewport: { width: 375, height: 812 } });
}

const { passed, failed } = summary();
console.log(`\nModerate and minor (not failing):\n${[...new Set(minor)].join("\n") || "none"}`);
console.log(`\n${passed} passed, ${failed} failed`);
await browser.close();
process.exit(failed ? 1 : 0);
