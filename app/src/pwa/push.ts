// Web Push (6.3), only when the server has the push feature: ask for notification permission (from a button press),
// subscribe with the server's VAPID key (GET /api/push/key) and send the subscription (POST /api/push/subscribe).
// A 503 from the key call means "push is not set up on this server": a plain note, not an error.
import { ApiError, type RuntimeApi } from "@shared/runtimeApi";
import type { PushSubscriptionBody } from "@shared/types";
import { swRegistration } from "./register";

export function pushSupported(): boolean {
  return typeof window !== "undefined" && "Notification" in window && "PushManager" in window && "serviceWorker" in navigator;
}

export const PUSH_NOT_SET_UP = "Push notifications are not set up on this server.";

/** The VAPID public key (base64url) as the bytes PushManager.subscribe wants. */
export function keyBytes(base64url: string): Uint8Array {
  const base64 = (base64url + "=".repeat((4 - (base64url.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(base64);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

/** The parts of a PushSubscription the contract asks for; null when the browser gave no keys. */
export function subscriptionBody(json: PushSubscriptionJSON): PushSubscriptionBody | null {
  const { endpoint, keys } = json;
  if (!endpoint || !keys?.p256dh || !keys.auth) return null;
  return { endpoint, expirationTime: json.expirationTime ?? null, keys: { p256dh: keys.p256dh, auth: keys.auth } };
}

/** True when this browser already has a push subscription for the app. */
export async function isSubscribed(): Promise<boolean> {
  if (!pushSupported()) return false;
  const registration = await swRegistration();
  return (await registration?.pushManager.getSubscription()) != null;
}

export type PushOutcome = { ok: true } | { ok: false; message: string };

/** Subscribe this browser. Call only after notification permission is granted. */
export async function subscribeToPush(api: Pick<RuntimeApi, "getPushKey" | "subscribePush">): Promise<PushOutcome> {
  if (!pushSupported()) return { ok: false, message: "This browser cannot receive push notifications." };
  const registration = await swRegistration();
  if (!registration) return { ok: false, message: "Push needs the installed app, opened over HTTPS (it is off in the development server)." };

  let key: string;
  try {
    key = (await api.getPushKey()).key;
  } catch (e) {
    if (e instanceof ApiError && e.status === 503) return { ok: false, message: PUSH_NOT_SET_UP };
    return { ok: false, message: e instanceof Error ? e.message : "Push notifications are not available right now." };
  }

  let subscription: PushSubscription;
  try {
    const ready = await navigator.serviceWorker.ready;
    subscription =
      (await ready.pushManager.getSubscription()) ??
      (await ready.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) }));
  } catch (e) {
    return { ok: false, message: `The browser could not turn on push: ${e instanceof Error ? e.message : String(e)}` };
  }

  const body = subscriptionBody(subscription.toJSON());
  if (!body) return { ok: false, message: "The browser gave an incomplete push subscription." };
  try {
    await api.subscribePush(body);
    return { ok: true };
  } catch (e) {
    return { ok: false, message: e instanceof Error ? e.message : "The server did not accept the push subscription." };
  }
}
