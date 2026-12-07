# Testing Orbis on a phone

Phones only allow the service worker (offline start), location, install to home screen and push on a **secure
origin**: `https://…` or `http://localhost`. A laptop address such as `http://192.168.1.20:8000` is not secure, so on
a phone it opens the app but turns those features off. The simple way round it is an HTTPS tunnel to the backend.

The backend serves everything from one origin: the app at `/`, the console at `/console/` and the API at `/api`.
So the tunnel needs no CORS settings.

## 1. Build both front ends

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-all.ps1     # Windows
bash scripts/build-all.sh                                          # macOS / Linux
```

Or from `app/`: `npm run build:all`. Rebuild after every front-end change; the backend serves `app/dist` and
`dashboard/dist`.

## 2. Start the backend

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start-demo.ps1    # offline demo: memory store, mock weather, canned
powershell -ExecutionPolicy Bypass -File scripts\start-real.ps1    # real use: reads .env (Supabase, Gemini, live weather)
```

Both listen on `0.0.0.0:8000`. Check `http://localhost:8000/` opens the app on the laptop first.

## 3. Open an HTTPS tunnel

Either tool works; neither needs an account for a quick test.

```powershell
cloudflared tunnel --url http://localhost:8000      # prints https://<random>.trycloudflare.com
ngrok http 8000                                     # prints https://<random>.ngrok-free.app (needs a free ngrok login)
```

Open the printed `https://` address on the phone. The address changes every time the tunnel restarts, so an installed
app from an old address will not reach the new one: install again from the new address.

Anyone with the link can use the backend while the tunnel is open. Stop the tunnel (Ctrl+C) when you are done.

## 4. Install to the home screen

**Android (Chrome).** Open the app, go to **More → Install Orbis** and press **Install Orbis**. If the button is not
there, use Chrome's menu (⋮) → **Install app** or **Add to Home screen**. The app then opens full screen from its icon.

**iPhone / iPad (Safari).** iOS shows no install prompt. Open the address in **Safari** (not Chrome), press
**Share → Add to Home Screen**, then open Orbis from the new icon. Push notifications on iOS need iOS 16.4 or later
and only work in the installed app.

## 5. Grant permissions

Nothing is asked on its own. Everything is asked from a button press:

| Permission | Where | Notes |
|---|---|---|
| Location | **More → Permissions → Allow**, or **Trip → Share my location** | Only while the Trip screen is open; at most one position every 8 seconds. Needs the server's `live` feature. |
| Notifications | **More → Permissions → Allow** | Shown only when the server has the `push` feature. If the server has no push keys, the screen says "Push notifications are not set up on this server" (this is not an error). Reminders still show on the Trip screen without push. |
| Keep screen on | automatic while sharing location | No prompt; the screen stays on while **Share my location** is on and the Trip screen is open. |

If you blocked something by mistake: Android Chrome → the lock icon left of the address → **Permissions**; iPhone →
**Settings → Safari → Location** (or **Settings → Notifications → Orbis** for the installed app).

## 6. Checks to do by hand on a phone

These could not be run in this repo's automated tests (they need a real device):

- [ ] The app opens over the tunnel's `https://` address and every tab loads.
- [ ] **Install**: Android shows the install button or menu entry; the installed icon opens full screen without the
      browser bar. iPhone: Add to Home Screen works from Safari.
- [ ] **Offline start**: open the app once, turn on flight mode, open it again. The app appears with the black
      "You are offline" bar; trip data that needs the server does not load, and nothing crashes.
- [ ] **Location**: on the Trip screen turn on **Share my location**, allow it, and see "Position sent N times" grow
      (about every 8 seconds while moving). The screen does not lock while sharing.
- [ ] **Navigate in Google Maps** opens the Maps app with directions.
- [ ] **Drag to reorder** a stop with a finger on the Itinerary screen (the automated tests used Move up / Move down).
- [ ] **Push** (only on a server with push set up): allow notifications on the More screen, lock the phone, trigger a
      reminder, and see the notification; tapping it opens Orbis.
- [ ] **Update**: rebuild the app, reopen it on the phone, and see "A new version of Orbis is ready" with **Reload**.

## 7. Checks that run on the laptop

`cd app && npm run build && npm run test:e2e:pwa` (`app/tests/pwa.mjs`) starts the backend itself (memory store, mock weather, canned
recommender, `ALNS_ITERATIONS=20`, port 8010), opens the built app in headless Chromium and checks:

- the backend serves the app at `/`, and `sw.js` comes with `Cache-Control: no-cache` and its file list filled in;
- the service worker registers and controls the page;
- Chrome reports the app installable (`Page.getInstallabilityErrors` is empty, the manifest parses);
- the shell is precached and no `/api`, `/console`, `/health` or `/ws` answer is in any cache;
- an offline reload shows the shell and the offline bar;
- `/console/` still serves the console, not the app;
- a push message `{title, body, tag}` becomes a notification (sent with Chrome DevTools, not a real push service).

`npm run test:e2e:backend` (`app/tests/flow-backend.mjs`) runs the traveller journey on the same backend-served
build (plan, remove with replacement, undo, restore, reload). `npm run test:e2e` runs every app test.

Lighthouse is not installed in this repo. If you have Chrome, DevTools → **Lighthouse** → **Progressive Web App** on
`http://localhost:8000/` gives the same answers by hand. DevTools → **Application** shows the manifest, the service
worker (with a **Push** button to test the handler) and **Cache Storage** (only `orbis-shell-…` and
`orbis-tiles-v1`; no `/api`).

## What the service worker does

- Precaches the app: `index.html`, the JavaScript and CSS, the Latin fonts, icons and the manifest. A new build gets a
  new cache and the old one is deleted.
- Never caches `/api`, `/ws`, `/console`, `/docs` or `/health`. They always go to the network.
- Opening a page while offline shows the cached app.
- Map tiles from OpenStreetMap are kept (at most 200) so recently seen map areas show offline.
- Only production builds register it; `npm run dev` never does, so development is never served stale files.
- To start clean on a phone: browser settings → site settings → Orbis → **Clear & reset**.
