// React hook: ask the server once which v2 features exist. Starts with everything off (or on for ?mock=1) so the
// first render never shows a feature the server does not have.
import { useEffect, useState } from "react";
import { ALL_FEATURES_ON } from "./mockRuntime";
import { NO_FEATURES, resolveCapabilities, type ResolvedCapabilities } from "./capabilities";
import type { RuntimeApi } from "./runtimeApi";

export interface CapabilitiesState extends ResolvedCapabilities {
  loading: boolean;
}

export function useCapabilities(api: Pick<RuntimeApi, "getCapabilities">, mock: boolean): CapabilitiesState {
  const [state, setState] = useState<CapabilitiesState>(() => ({
    capabilities: mock ? ALL_FEATURES_ON : NO_FEATURES,
    source: mock ? "mock" : "fallback",
    error: null,
    loading: !mock,
  }));

  useEffect(() => {
    let alive = true;
    resolveCapabilities(api, mock).then((resolved) => {
      if (alive) setState({ ...resolved, loading: false });
    });
    return () => {
      alive = false;
    };
  }, [api, mock]);

  return state;
}
