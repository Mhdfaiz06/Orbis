// Registers /sw.js in production builds only (the dev server never registers it), when the browser supports it.
// A new build waits until the traveller presses "Reload" on the "Update available" bar (useUpdateAvailable).
import { useEffect, useState } from "react";

let waiting: ServiceWorker | null = null;
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((l) => l());

export function serviceWorkerSupported(): boolean {
  return typeof navigator !== "undefined" && "serviceWorker" in navigator;
}

/** The registration, or null in the dev server, in unsupported browsers and before it is ready. */
export async function swRegistration(): Promise<ServiceWorkerRegistration | null> {
  if (!serviceWorkerSupported()) return null;
  return (await navigator.serviceWorker.getRegistration("/")) ?? null;
}

function track(worker: ServiceWorker | null): void {
  if (!worker) return;
  const check = () => {
    // "installed" with a controller present means it is an update, not the first install.
    if (worker.state === "installed" && navigator.serviceWorker.controller) {
      waiting = worker;
      notify();
    }
  };
  check();
  worker.addEventListener("statechange", check);
}

/** Call once at start (main.tsx). */
export function registerServiceWorker(): void {
  if (!import.meta.env.PROD || !serviceWorkerSupported()) return;

  let reloading = false;
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (!waiting || reloading) return; // the first install also changes the controller: no reload then
    reloading = true;
    window.location.reload();
  });

  window.addEventListener("load", () => {
    navigator.serviceWorker
      .register("/sw.js", { scope: "/" })
      .then((registration) => {
        track(registration.waiting);
        registration.addEventListener("updatefound", () => track(registration.installing));
      })
      .catch((e: unknown) => console.warn(`Offline support is off: ${e instanceof Error ? e.message : String(e)}`));
  });
}

/** Activate the waiting build; the page reloads when it takes over. */
export function applyUpdate(): void {
  waiting?.postMessage({ type: "SKIP_WAITING" });
}

export function useUpdateAvailable(): boolean {
  const [available, setAvailable] = useState(() => waiting !== null);
  useEffect(() => {
    const update = () => setAvailable(waiting !== null);
    listeners.add(update);
    return () => {
      listeners.delete(update);
    };
  }, []);
  return available;
}
