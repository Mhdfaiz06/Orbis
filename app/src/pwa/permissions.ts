// Permission state for the Permissions centre. Reading state never prompts; request* functions are only called
// from a button press. Everything is feature-detected.
export type PermissionView = "granted" | "denied" | "prompt" | "unsupported" | "unknown";

export async function locationPermission(): Promise<PermissionView> {
  if (!("geolocation" in navigator)) return "unsupported";
  if (!navigator.permissions?.query) return "unknown";
  try {
    return (await navigator.permissions.query({ name: "geolocation" })).state;
  } catch {
    return "unknown"; // some browsers do not answer for geolocation
  }
}

/** Ask once (shows the browser prompt if not decided yet). */
export function requestLocation(): Promise<PermissionView> {
  return new Promise((resolve) => {
    if (!("geolocation" in navigator)) return resolve("unsupported");
    navigator.geolocation.getCurrentPosition(
      () => resolve("granted"),
      (e) => resolve(e.code === e.PERMISSION_DENIED ? "denied" : "granted"),
      { timeout: 15_000, maximumAge: 60_000 },
    );
  });
}

export function notificationPermission(): PermissionView {
  if (!("Notification" in window)) return "unsupported";
  return Notification.permission === "default" ? "prompt" : Notification.permission;
}

export async function requestNotifications(): Promise<PermissionView> {
  if (!("Notification" in window)) return "unsupported";
  const result = await Notification.requestPermission();
  return result === "default" ? "prompt" : result;
}

export const PERMISSION_TEXT: Record<PermissionView, string> = {
  granted: "Allowed",
  denied: "Blocked",
  prompt: "Not asked yet",
  unsupported: "Not supported in this browser",
  unknown: "Unknown",
};
