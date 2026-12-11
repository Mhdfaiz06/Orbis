import { MockBackend } from "../mock";
import { MOCK_PLAN } from "../mock";
import type { HourWeather } from "../types";
import { hourAt, hourNow, skyOfCondition, skyOfHour, skyText } from "../weatherView";
import { equal, ok, test } from "./harness";

const h = (over: Partial<HourWeather>): HourWeather => ({ hour: 10, pop: 0, mm: 0, code: 0, visibility_m: 20000, temp_c: 22, wind_kmh: null, ...over });

test("weather: report hours map to one sky, with the backend's thresholds", () => {
  equal(skyOfHour(h({ code: 0 })), "clear", "clear");
  equal(skyOfHour(h({ code: 3 })), "cloudy", "overcast");
  equal(skyOfHour(h({ code: 45 })), "fog", "fog code");
  equal(skyOfHour(h({ code: 3, visibility_m: 600 })), "fog", "low visibility");
  equal(skyOfHour(h({ code: 61 })), "rain", "rain code");
  equal(skyOfHour(h({ code: 3, pop: 70 })), "rain", "likely rain");
  equal(skyOfHour(h({ code: 65 })), "heavy_rain", "heavy code");
  equal(skyOfHour(h({ code: 3, mm: 6 })), "heavy_rain", "heavy amount");
  equal(skyOfHour(h({ code: 95 })), "storm", "thunderstorm");
  equal(skyOfHour(h({ code: null })), "unknown", "no data");
  equal([skyOfCondition("heavy_rain"), skyOfCondition("storm"), skyOfCondition("nope")], ["heavy_rain", "storm", "unknown"], "API condition strings");
  equal(skyText("rain", 18.6), "Rain · 19°", "label with temperature");
  equal(skyText("clear", null), "Clear", "label without temperature");
});

test("weather: the hour now, and the hour a stop starts", () => {
  const reply = { provider: "open-meteo", condition: "rain", hourly: [9, 10, 11].map((x) => ({ at: `2026-12-12T${String(x).padStart(2, "0")}:00:00`, condition: x === 10 ? "rain" : "clear", precipitation_mm: 0, temp_c: 20 })) };
  equal(hourNow(reply, "2026-12-12T10:42:00")?.condition, "rain", "this hour");
  equal(hourNow(reply, "2026-12-12T22:10:00")?.at.slice(11, 13), "11", "daytime-only source: the nearest hour");
  equal(hourNow(reply, "2026-12-13T10:00:00"), null, "another day: nothing");
  const hours = [h({ hour: 9 }), h({ hour: 14, code: 65 })];
  equal(skyOfHour(hourAt(hours, "14:20") as HourWeather), "heavy_rain", "arrival 14:20 reads 14:00");
  equal(hourAt(hours, "18:00"), null, "no row for that hour");
});

test("weather: the offline demo answers like GET /api/weather", async () => {
  const reply = await new MockBackend(MOCK_PLAN.itinerary).weatherAt(10.09, 77.06, "2026-12-12");
  ok(reply.provider === "mock" && reply.hourly.length > 10, "daytime hours");
  ok(reply.hourly.every((x) => x.at.startsWith("2026-12-12T") && skyOfCondition(x.condition) !== "unknown"), "each hour has a known sky");
});
