// Orbis service worker (hand-written, docs/FAIZ_V2_BUILD.md 6.1).
// - Precaches the app shell. The build (scripts/sw-precache.mjs) replaces the two placeholders below with the built
//   file list and a version; in the dev server this file is never registered.
// - Never caches /api, /ws, /console (the operator dashboard), /docs or /health: those always go to the network.
// - Navigations fall back to the cached index.html when offline; map tiles use a capped stale-while-revalidate cache.
// - Shows push messages {title, body, tag} (docs/API_V2.md section 6) and opens the app when one is tapped.
/* eslint-env serviceworker */

const VERSION = "__ORBIS_SW_VERSION__";
const PRECACHE = ["__ORBIS_PRECACHE__"];

const SHELL_CACHE = `orbis-shell-${VERSION}`;
const TILE_CACHE = "orbis-tiles-v1";
const TILE_HOSTS = ["tile.openstreetmap.org", "tiles.openfreemap.org"]; // raster fallback, vector map (style, tiles, fonts)
const TILE_MAX_ENTRIES = 400;
const NETWORK_ONLY = ["/api/", "/ws/", "/console", "/docs", "/redoc", "/openapi.json", "/health"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(SHELL_CACHE)
      .then((cache) => cache.addAll(PRECACHE.filter((url) => !url.startsWith("__")))),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) => Promise.all(names.filter((n) => n.startsWith("orbis-shell-") && n !== SHELL_CACHE).map((n) => caches.delete(n))))
      .then(() => self.clients.claim()),
  );
});

// The page asks for this after the traveller presses "Reload" on the "Update available" bar.
self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SKIP_WAITING") self.skipWaiting();
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);

  if (url.origin === self.location.origin) {
    if (NETWORK_ONLY.some((prefix) => url.pathname.startsWith(prefix))) return; // network only, never cached
    if (request.mode === "navigate") {
      event.respondWith(navigation(request));
      return;
    }
    event.respondWith(shellAsset(request));
    return;
  }

  if (TILE_HOSTS.includes(url.hostname)) event.respondWith(tile(request));
});

/** Network first, so a new build shows at once; the cached index.html when offline. */
async function navigation(request) {
  try {
    return await fetch(request);
  } catch (error) {
    const cached = await caches.match("/", { cacheName: SHELL_CACHE });
    if (cached) return cached;
    throw error;
  }
}

/** Built files have content hashes, so the precached copy is always right; anything else goes to the network. */
async function shellAsset(request) {
  const cached = await caches.match(request, { cacheName: SHELL_CACHE, ignoreSearch: true });
  return cached || fetch(request);
}

/** Stale-while-revalidate with at most TILE_MAX_ENTRIES tiles (oldest removed first). */
async function tile(request) {
  const cache = await caches.open(TILE_CACHE);
  const cached = await cache.match(request);
  const fresh = fetch(request)
    .then(async (response) => {
      if (response.ok) {
        await cache.put(request, response.clone());
        await trim(cache);
      }
      return response;
    })
    .catch(() => cached || Response.error());
  return cached || fresh;
}

async function trim(cache) {
  const keys = await cache.keys();
  for (let i = 0; i < keys.length - TILE_MAX_ENTRIES; i += 1) await cache.delete(keys[i]);
}

self.addEventListener("push", (event) => {
  let message = {};
  try {
    message = event.data ? event.data.json() : {};
  } catch {
    message = { body: event.data ? event.data.text() : "" };
  }
  const title = typeof message.title === "string" && message.title ? message.title : "Orbis";
  const options = { body: typeof message.body === "string" ? message.body : "", icon: "/icons/icon-192.png", badge: "/icons/icon-192.png" };
  if (typeof message.tag === "string" && message.tag) options.tag = message.tag;
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
      const open = windows.find((w) => new URL(w.url).origin === self.location.origin);
      if (open) return open.focus();
      return self.clients.openWindow("/#/trip");
    }),
  );
});
