import { NO_FEATURES, normaliseCapabilities, resolveCapabilities } from "../capabilities";
import { ALL_FEATURES_ON, FEATURES } from "../mockRuntime";
import { ApiError } from "../runtimeApi";
import type { Capabilities } from "../types";
import { equal, ok, test } from "./harness";

const failing = (error: unknown) => ({ getCapabilities: async (): Promise<Capabilities> => { throw error; } });
const answering = (body: unknown) => ({ getCapabilities: async () => body as Capabilities });

test("mock mode turns every feature on without calling the server", async () => {
  let called = false;
  const resolved = await resolveCapabilities({ getCapabilities: async () => { called = true; return NO_FEATURES; } }, true);
  equal(resolved.source, "mock", "source");
  ok(FEATURES.every((f) => resolved.capabilities.features[f]), "all on");
  ok(!called, "server not asked");
});

test("old backend without the endpoint (404) falls back to v1 only: every flag false", async () => {
  const resolved = await resolveCapabilities(failing(new ApiError("not_found", "Not Found", 404)), false);
  equal(resolved.source, "fallback", "source");
  equal(resolved.capabilities, NO_FEATURES, "all off");
  ok(resolved.error !== null, "reason kept");
});

test("network failure and a strange answer also fall back without throwing", async () => {
  equal((await resolveCapabilities(failing(new TypeError("Failed to fetch")), false)).capabilities, NO_FEATURES, "network");
  equal((await resolveCapabilities(answering("<html>"), false)).capabilities, NO_FEATURES, "HTML string");
  equal((await resolveCapabilities(answering(null), false)).capabilities, NO_FEATURES, "null");
});

test("server answer is used as is for known flags; missing or non-boolean flags are false", async () => {
  const resolved = await resolveCapabilities(answering({ version: 2, features: { groups: true, agent: true, mode: "yes", extra: true } }), false);
  equal(resolved.source, "server", "source");
  equal(resolved.capabilities.features.groups, true, "groups");
  equal(resolved.capabilities.features.agent, true, "agent");
  equal(resolved.capabilities.features.mode, false, "non-boolean is false");
  equal(resolved.capabilities.features.sim, false, "missing is false");
  equal(Object.keys(resolved.capabilities.features).sort(), [...FEATURES].sort(), "exactly the 12 flags");
});

test("normalise keeps the version and the shape of ALL_FEATURES_ON", () => {
  equal(normaliseCapabilities(ALL_FEATURES_ON), ALL_FEATURES_ON, "round trip");
  equal(normaliseCapabilities({ version: 2, features: { place_search: true } }).features.place_search, true, "place_search recognised");
});
