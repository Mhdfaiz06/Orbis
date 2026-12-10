// The one map component (docs/webapp/5_MAPS_UX_PROMPT.md "Map library"): MapLibre GL when the browser has WebGL,
// else Leaflet. Both load on demand (separate chunks). If MapLibre fails to start, Leaflet takes over.
import { Component, Suspense, lazy, useState, type ReactNode } from "react";
import { canUseMapLibre } from "./style";
import type { MapViewProps } from "./types";

const MapLibreView = lazy(() => import("./MapLibreView"));
const LeafletView = lazy(() => import("./LeafletView"));

class FallBack extends Component<{ onError: (e: Error) => void; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(error: Error) {
    this.props.onError(error);
  }
  render() {
    return this.state.failed ? null : this.props.children;
  }
}

export default function MapView(props: MapViewProps) {
  const [gl, setGl] = useState(() => canUseMapLibre());
  const placeholder = <div className="map-view map-loading" aria-busy="true" aria-label={props.label} />;
  return (
    <Suspense fallback={placeholder}>
      {gl ? (
        <FallBack
          onError={(e) => {
            console.warn(`MapLibre failed (${e.message}); using Leaflet.`);
            setGl(false);
          }}
        >
          <MapLibreView {...props} />
        </FallBack>
      ) : (
        <LeafletView {...props} />
      )}
    </Suspense>
  );
}

export type { MapViewProps } from "./types";
