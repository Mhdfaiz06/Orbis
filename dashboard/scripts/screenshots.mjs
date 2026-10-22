// Screenshots of the day planner (npm run screenshots). Needs the dev server on :5173;
// the live result also needs the backend on :8000. Output: dashboard/screenshots/ (git-ignored).
import { mkdirSync } from "node:fs";
import { chromium } from "playwright";

const BASE = process.env.UI_URL ?? "http://localhost:5173";
const OUT = new URL("../screenshots/", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch();
const desktop = { viewport: { width: 1440, height: 900 } };

async function shot(page, name) {
  await page.waitForTimeout(1200); // let map tiles settle
  await page.screenshot({ path: `${OUT}${name}.png` });
  console.log(`saved ${name}.png`);
}

async function plan(page, days) {
  await page.getByRole("radio", { name: String(days), exact: true }).click();
  await page.getByRole("button", { name: "Plan trip" }).click();
  await page.locator(".trip, .error").first().waitFor({ timeout: 180_000 });
}

// 1. Form
let page = await browser.newPage(desktop);
await page.goto(BASE);
await page.getByRole("button", { name: "Plan trip" }).waitFor();
await shot(page, "1-form");

// 2. Live 3-day result, 3. a day tab
if (process.env.SKIP_LIVE !== "1") {
  await plan(page, 3);
  await shot(page, "2-result-3-days");
  await page.getByRole("tab", { name: "Day 2" }).click();
  await page.locator(".card").first().click();
  await shot(page, "3-day-2-tab");
}
await page.close();

// 4. Mock mode
page = await browser.newPage(desktop);
await page.goto(`${BASE}/?mock=1`);
await page.getByRole("button", { name: "Plan trip" }).click();
await page.locator(".trip").waitFor();
await shot(page, "4-mock-mode");
await page.close();

// 5. Error states: ranking service failure (502) and backend unreachable
page = await browser.newPage(desktop);
await page.route("**/api/plan", (route) =>
  route.fulfill({ status: 502, contentType: "application/json", body: JSON.stringify({ detail: "Live recommender failed after 2 attempt(s): timeout" }) }),
);
await page.goto(BASE);
await plan(page, 2);
await shot(page, "5-error-502");
await page.close();

page = await browser.newPage(desktop);
await page.route("**/api/**", (route) => route.abort("connectionrefused"));
await page.goto(BASE);
await page.getByText("Could not reach the planner").first().waitFor();
await shot(page, "6-backend-unreachable");
await page.close();

// 7. Phone width (390 x 844): form, then the example plan with the pinned map, then a focused card.
page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
await page.goto(`${BASE}/?mock=1`);
await page.getByRole("button", { name: "Plan trip" }).waitFor();
await shot(page, "7-phone-form");
await page.getByRole("button", { name: "Plan trip" }).click();
await page.locator(".trip").waitFor();
await shot(page, "8-phone-result");
await page.getByRole("tab", { name: "Day 2" }).click();
await page.locator(".card").nth(3).click();
await shot(page, "9-phone-day-2-focused");
await page.close();

await browser.close();
