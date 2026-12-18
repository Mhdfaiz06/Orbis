// Spec 15 end to end (Playwright library + node): Launch -> wizard -> preview -> edit -> Proceed -> map -> mini-map ->
// drag -> full-screen -> dock hides after 3 s and returns on the grab pill; the slider by drag, track tap, buttons
// and keys. Runs against a dev server: BASE (default http://localhost:5174) with ?mock=1, or LIVE=1 for the backend
// the dev server points at. Widths 375x812 and 360x640. Screenshots in SHOTS (default app/tests/shots/expo/).
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium } from "playwright";
import { makeRunner } from "./helpers.mjs";

const BASE = process.env.BASE ?? "http://localhost:5174";
const LIVE = process.env.LIVE === "1";
const QUERY = LIVE ? "" : "?mock=1";
const SHOTS = process.env.SHOTS ?? new URL("./shots/expo/", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
mkdirSync(SHOTS, { recursive: true });

const browser = await chromium.launch();
const { check, summary } = makeRunner(browser, { only: process.env.ONLY ?? "", shots: SHOTS });
const SIZES = [
  { width: 375, height: 812 },
  { width: 360, height: 640 },
];

const shot = (page, name) => page.screenshot({ path: `${SHOTS}${name}.png` });

async function noHorizontalScroll(page) {
  const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  assert.ok(over <= 1, `horizontal scroll of ${over}px`);
}

async function smallTargets(page) {
  // every visible button, link, input and slider is at least 48 x 48 px (hidden or inline text links excepted)
  return page.evaluate(() => {
    const bad = [];
    for (const el of document.querySelectorAll("button, [role=slider], input:not([type=hidden]), select, a.button")) {
      const r = el.getBoundingClientRect();
      const st = getComputedStyle(el);
      if (r.width === 0 || r.height === 0 || st.visibility === "hidden") continue;
      if (el.closest(".sr-only") || el.classList.contains("skip-link")) continue;
      if (el.matches("input[type=checkbox], input[type=radio]")) continue; // the 48 px row around them is the target
      if (r.height < 47.5 || r.width < 47.5) bad.push(`${el.tagName.toLowerCase()}${el.dataset.testid ? `[${el.dataset.testid}]` : ""} ${Math.round(r.width)}x${Math.round(r.height)}`);
    }
    return bad;
  });
}

for (const size of SIZES) {
  const tag = `${size.width}x${size.height}`;

  await check(`launch empty state ${tag}`, async (page) => {
    const loaded = [];
    page.on("request", (r) => loaded.push(r.url()));
    await page.goto(`${BASE}/${QUERY}#/`);
    await page.getByTestId("launch").waitFor();
    await page.getByTestId("plan-a-trip").waitFor();
    assert.equal(await page.getByTestId("dock").count(), 0, "no dock on Launch");
    await noHorizontalScroll(page);
    await page.waitForTimeout(500);
    // U27: the first paint of Launch loads neither the map nor the wizard
    const heavy = loaded.filter((u) => /MapHome|maplibre|MapLibreView|leaflet|\/flow\/Wizard|\/flow\/Preview|Wizard-|Preview-/i.test(u));
    assert.deepEqual(heavy, [], "no map or wizard code on Launch");
    await shot(page, `launch-empty-${tag}`);
  }, { viewport: size });

  await check(`wizard to preview to map ${tag}`, async (page) => {
    await page.goto(`${BASE}/${QUERY}#/`);
    await page.getByTestId("plan-a-trip").click();
    await page.getByTestId("wizard").waitFor();
    assert.equal(await page.getByTestId("dock").count(), 0, "no dock in the wizard");
    // Next is disabled with a reason until a place is chosen
    assert.ok(await page.getByTestId("wizard-next").isDisabled());
    assert.match(await page.getByTestId("next-reason").innerText(), /Pick a district/);
    await page.getByTestId("region-munnar").click();
    await noHorizontalScroll(page);
    await shot(page, `wizard-where-${tag}`);
    await page.getByTestId("wizard-next").click();

    // Who: the person row follows the counters
    await page.getByTestId("count-children-plus").click();
    await page.getByTestId("count-elders-plus").click();
    assert.equal(await page.getByTestId("person-text").innerText(), "2 adults, 1 elder, 1 child");
    await page.getByTestId("group-family").click();
    await page.getByTestId("suggestions").waitFor();
    await noHorizontalScroll(page);
    await shot(page, `wizard-who-${tag}`);
    // Back keeps the values
    await page.getByTestId("wizard-back").click();
    await page.getByTestId("wizard-next").click();
    assert.equal(await page.getByTestId("person-text").innerText(), "2 adults, 1 elder, 1 child");
    await page.getByTestId("wizard-next").click();

    // Days: split the day, the capacity line updates
    const before = await page.getByTestId("capacity-0").innerText();
    await page.getByTestId("split-0").click();
    await page.getByTestId("window-1-1").waitFor().catch(() => {});
    assert.equal(await page.locator("[data-testid^=window-start-0-]").count(), 2, "two windows after Add a break");
    const after = await page.getByTestId("capacity-0").innerText();
    assert.notEqual(before, after, "capacity follows the window");
    await noHorizontalScroll(page);
    await shot(page, `wizard-days-${tag}`);
    await page.getByTestId("wizard-next").click();

    // Interests: slider by buttons, keys, track tap and number field
    await page.getByTestId("interest-devotional").click();
    const slider = page.getByTestId("slider-nature-track");
    await page.getByTestId("slider-nature-plus").click();
    assert.equal(await slider.getAttribute("aria-valuenow"), "55");
    await slider.focus();
    await page.keyboard.press("PageUp");
    assert.equal(await slider.getAttribute("aria-valuenow"), "75");
    await page.keyboard.press("ArrowLeft");
    assert.equal(await slider.getAttribute("aria-valuenow"), "70");
    const box = await slider.boundingBox();
    await page.mouse.click(box.x + box.width * 0.8, box.y + box.height / 2);
    assert.equal(await slider.getAttribute("aria-valuenow"), "80");
    await page.mouse.move(box.x + box.width * 0.8, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.7, box.y + box.height / 2, { steps: 4 });
    await page.mouse.up();
    assert.equal(await slider.getAttribute("aria-valuenow"), "70");
    await page.getByTestId("slider-devotional-number").fill("30");
    const sentence = await page.getByTestId("mix-sentence").innerText();
    const m = sentence.match(/About (\d+) of (\d+) stops will be nature, (\d+) devotional/);
    assert.ok(m, sentence);
    assert.ok(Math.abs(Number(m[1]) / Number(m[2]) - 0.7) <= 0.15, `the split follows 70/30: ${sentence}`);
    await noHorizontalScroll(page);
    await shot(page, `wizard-interests-${tag}`);
    await page.getByTestId("wizard-next").click();

    await page.getByTestId("pace-relaxed").click();
    await shot(page, `wizard-pace-${tag}`);
    await page.getByTestId("wizard-next").click();
    await shot(page, `wizard-extras-${tag}`);
    await page.getByTestId("wizard-next").click();

    // preview: no map, Why chips, Proceed
    await page.getByTestId("preview").waitFor({ timeout: 60000 });
    await page.getByTestId("timeline").waitFor();
    assert.equal(await page.locator(".maplibregl-canvas, .leaflet-container").count(), 0, "no map before Proceed");
    const why = page.locator("[data-testid^=why-]").first();
    await why.waitFor();
    await why.click();
    await page.getByTestId("why-list").waitFor();
    await page.keyboard.press("Escape");
    // edit: move the second stop up (button alternative to drag), then remove one with Undo
    const second = page.locator("[data-testid^=up-]").nth(1);
    await second.click();
    await page.getByTestId("flow-snack").waitFor();
    await noHorizontalScroll(page);
    await shot(page, `preview-${tag}`);
    await page.getByTestId("proceed").click();

    // the map home, with the dock; the sheet at half shows the mini-map
    await page.getByTestId("map-home").waitFor({ timeout: 30000 });
    await page.getByTestId("dock").waitFor();
    await page.getByTestId("day-strip").waitFor();
    await shot(page, `map-peek-${tag}`);
    await page.getByTestId("sheet-handle").click();
    await page.getByTestId("pip").waitFor();
    const pip = await page.getByTestId("home-map").boundingBox();
    assert.ok(pip.width <= 140 && pip.height <= 184, `mini-map is small (${pip.width}x${pip.height})`);
    // drag it; it stays inside the screen
    await page.mouse.move(pip.x + 40, pip.y + 60);
    await page.mouse.down();
    await page.mouse.move(pip.x + 400, pip.y + 60, { steps: 6 });
    await page.mouse.up();
    const moved = await page.getByTestId("home-map").boundingBox();
    assert.ok(moved.x > pip.x && moved.x + moved.width <= size.width, "dragged and clamped inside the viewport");
    await shot(page, `map-pip-${tag}`);
    // corner menu alternative
    await page.getByTestId("pip-menu").click();
    await page.getByTestId("pip-top-left").click();
    // full screen; the dock hides after 3 s, the grab pill brings it back
    await page.getByTestId("pip-expand").click();
    await page.getByTestId("back-to-details").waitFor();
    await page.waitForTimeout(3600);
    assert.ok(await page.getByTestId("dock").evaluate((d) => d.classList.contains("is-hidden")), "dock hidden after 3 s");
    assert.equal(await page.getByTestId("dock").getAttribute("inert"), "", "hidden dock is inert");
    await shot(page, `map-full-hidden-${tag}`);
    await page.getByTestId("grab-pill").click();
    assert.ok(!(await page.getByTestId("dock").evaluate((d) => d.classList.contains("is-hidden"))), "dock back after the grab pill");
    await page.getByTestId("back-to-details").click();
    await page.getByTestId("bottom-sheet").waitFor();
    // Back from the map goes to Launch, which lists the trip
    await page.getByTestId("home-back").click();
    await page.getByTestId("launch").waitFor();
    await page.locator("[data-testid=current-trip], [data-testid^=trip-]").first().waitFor();
    await shot(page, `launch-with-trip-${tag}`);
  }, { viewport: size });

  await check(`close saves a draft, resume brings it back ${tag}`, async (page) => {
    await page.goto(`${BASE}/${QUERY}#/`);
    await page.getByTestId("plan-a-trip").click();
    await page.getByTestId("region-thekkady").click();
    await page.getByTestId("wizard-next").click();
    await page.getByTestId("count-adults-plus").click();
    await page.getByTestId("flow-close").click();
    await page.getByTestId("launch").waitFor();
    await page.getByTestId("resume-card").waitFor();
    await page.getByTestId("resume-plan").click();
    await page.getByTestId("wizard").waitFor();
    assert.equal(await page.getByTestId("wizard").getAttribute("data-step"), "who");
    assert.match(await page.getByTestId("person-text").innerText(), /^3 adults/);
    // browser Back goes up one level inside the wizard, never out of the app
    await page.goBack();
    await page.getByTestId("launch").waitFor();
  }, { viewport: size });

  await check(`touch targets on the wizard ${tag}`, async (page) => {
    await page.goto(`${BASE}/${QUERY}#/plan/where`);
    await page.getByTestId("wizard").waitFor();
    for (const step of ["where", "who", "days", "interests", "pace", "extras"]) {
      await page.goto(`${BASE}/${QUERY}#/plan/${step}`);
      await page.getByTestId("wizard").waitFor();
      await page.waitForTimeout(150);
      const bad = await smallTargets(page);
      assert.deepEqual(bad, [], `${step}: targets under 48 px`);
      await noHorizontalScroll(page);
    }
  }, { viewport: size });
}

const { passed, failed } = summary();
console.log(`\n${passed} passed, ${failed} failed`);
await browser.close();
process.exit(failed ? 1 : 0);
