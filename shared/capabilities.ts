// Which v2 features to show (docs/API_V2.md section 2). `?mock=1` turns everything on; an old backend without
// /api/capabilities (404) or any failure means "only the v1 screens": every flag false. Never throws.
import { ALL_FEATURES_ON, FEATURES } from "./mockRuntime";
import type { RuntimeApi } from "./runtimeApi";
import type { Capabilities, FeatureName } from "./types";

/** Used when the server cannot say: every v2 feature off. */
export const NO_FEATURES: Capabilities = {
  version: 2,
  features: Object.fromEntries(FEATURES.map((f) => [f, false])) as Record<FeatureName, boolean>,
};

export type CapabilitySource = "mock" | "server" | "fallback";

export interface ResolvedCapabilities {
  capabilities: Capabilities;
  source: CapabilitySource;
  /** Why the fallback was used (for the More screen and the console log). */
  error: string | null;
}

/** Keep the 15 known flags, each a real boolean; unknown extra flags are ignored, missing ones are false. */
export function normaliseCapabilities(raw: unknown): Capabilities {
  const features = (raw as { features?: Record<string, unknown> } | null)?.features;
  const version = (raw as { version?: unknown } | null)?.version;
  return {
    version: typeof version === "number" ? version : 2,
    features: Object.fromEntries(FEATURES.map((f) => [f, features?.[f] === true])) as Record<FeatureName, boolean>,
  };
}

export async function resolveCapabilities(api: Pick<RuntimeApi, "getCapabilities">, mock: boolean): Promise<ResolvedCapabilities> {
  if (mock) return { capabilities: clone(ALL_FEATURES_ON), source: "mock", error: null };

  try {
    const raw = await api.getCapabilities();
    if (!raw || typeof raw !== "object" || typeof (raw as { features?: unknown }).features !== "object") {
      return { capabilities: clone(NO_FEATURES), source: "fallback", error: "The server sent capabilities in an unknown shape." };
    }
    return { capabilities: normaliseCapabilities(raw), source: "server", error: null };
  } catch (e) {
    const message = e instanceof Error ? e.message : String(e);
    console.warn(`Capabilities unavailable, showing only the v1 features: ${message}`);
    return { capabilities: clone(NO_FEATURES), source: "fallback", error: message };
  }
}

const clone = (c: Capabilities): Capabilities => ({ version: c.version, features: { ...c.features } });
