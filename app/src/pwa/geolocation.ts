// Foreground location for live tracking: a watch that hands at most one position per 8 seconds to `onSend`
// (docs/API_V2.md section 5), and stops cleanly. Feature-detected; never asks for permission on its own: only call
// it from a button press.
export const MIN_SEND_INTERVAL_MS = 8_000;

export function geolocationSupported(): boolean {
  return typeof navigator !== "undefined" && "geolocation" in navigator;
}

/** True when enough time has passed since the last position was sent. */
export function shouldSend(lastSentAt: number | null, now: number, minMs = MIN_SEND_INTERVAL_MS): boolean {
  return lastSentAt === null || now - lastSentAt >= minMs;
}

export interface Fix {
  lat: number;
  lon: number;
  speed_kmh?: number;
}

/** Plain words for the Geolocation API's error codes. */
export function locationErrorText(error: GeolocationPositionError): string {
  switch (error.code) {
    case error.PERMISSION_DENIED:
      return "Location is blocked for this site. Allow it in the browser settings to share your position.";
    case error.POSITION_UNAVAILABLE:
      return "Your position is not available right now.";
    default:
      return "Finding your position took too long.";
  }
}

/** Start watching. Returns stop(). Positions closer than 8 s to the last sent one are skipped. */
export function watchLocation(onSend: (fix: Fix) => void, onError: (message: string) => void, now: () => number = Date.now): () => void {
  if (!geolocationSupported()) {
    onError("This browser cannot share its location.");
    return () => {};
  }
  let last: number | null = null;
  const id = navigator.geolocation.watchPosition(
    (p) => {
      const t = now();
      if (!shouldSend(last, t)) return;
      last = t;
      const speed = p.coords.speed;
      onSend({ lat: p.coords.latitude, lon: p.coords.longitude, ...(speed !== null && speed >= 0 ? { speed_kmh: Math.round(speed * 3.6) } : {}) });
    },
    (e) => onError(locationErrorText(e)),
    { enableHighAccuracy: true, maximumAge: 5_000, timeout: 20_000 },
  );
  return () => navigator.geolocation.clearWatch(id);
}

/** One position for "where am I now" (a trip planned for today starts here). Null when unavailable within
 * `timeoutMs`; never throws. Only call it from a button press (it may ask for permission). */
export function currentFix(timeoutMs = 4_000): Promise<Fix | null> {
  if (!geolocationSupported()) return Promise.resolve(null);
  return new Promise((resolve) => {
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ lat: p.coords.latitude, lon: p.coords.longitude }),
      () => resolve(null),
      { enableHighAccuracy: true, maximumAge: 30_000, timeout: timeoutMs },
    );
  });
}
