# Orbis monitor on n8n

n8n only schedules and notifies. All decisions are made by the backend (`backend/app/monitor/`): it checks conditions,
creates proposals and never changes an itinerary until the traveller accepts.

**n8n is optional.** The backend's built-in monitor loop (`MONITOR_AUTORUN`, on by default) is the default trigger and
needs nothing here; the backend also reruns the learning job itself when its results are older than `LEARN_REFRESH_S`.
Use these workflows for Telegram notifications or an outside schedule.

`GET /api/monitor/targets` lists each place with the same Open-Meteo fields (`hourly`, `timezone`) and the same
place grid as the per-stop weather chip (`backend/app/conditions/weather.py`), so both read the same forecast cells.
**The weather workflows are demo features and need `WEATHER_MODE=mock` on the backend.** The agent writes n8n's rain
into the mock forecast the monitor reads. In mock mode the app's weather chip shows mock weather (`MOCK_WEATHER`,
default `clear`, for every place and hour), not the rain n8n reported; that rain shows as the proposal banner. Do not
run mock mode on a server travellers use for live weather. With `WEATHER_MODE=live` the backend skips the webhook sync
without calling n8n: the monitor already reads the same Open-Meteo forecast itself.

| File | What it does |
|---|---|
| `orbis_monitor.json` | Every 15 min: `POST /api/monitor/tick` (header `X-Monitor-Token`) → if `proposals_created` is not empty, fetch the pending proposals, keep the new ones, send each `reason` and `explanation` on Telegram with a link to the app. |
| `orbis_monitor_demo.json` | Manual trigger for the demo: sets mocked rain tomorrow 09:00–12:00 (`POST /api/monitor/mock-weather`, only when the backend runs with `WEATHER_MODE=mock`), then the same tick and notify steps. |
| `orbis_learning_nightly.json` | Every night at 02:30 (Asia/Kolkata): `POST /api/learning/run` with `X-Monitor-Token`. Recomputes `place_stats`, `co_visits`, `leg_stats` and `place_peak` from the trip events; the answer has the row counts and `took_ms`. |
| `orbis_monitor_watchdog.json` | Every 5 min: `GET /api/monitor/status`. If `running` is not `true` (loop stopped, `MONITOR_AUTORUN=false`, or the backend does not answer), sends a Telegram alert with the mode, the time since the last check and `last_error`. |
| Weather workflow (n8n Cloud, older, not exported here) | Needs the backend reachable from n8n (a tunnel); the webhook above replaces it. Schedule → `GET /api/monitor/targets` (header `X-Monitor-Token`) → Split Out `fetches` → Open-Meteo per place (`lat`, `lon`, `hourly`, `timezone`, `start_date`, `end_date`) → Detect changes (Code) → `POST /api/agent/environmental-update` (header `X-Monitor-Token`) with `{"trip_id", "environmental_data": {"weather": {"rain": {date: [[from, to]]}}}}` → IF `status == "proposed"`, notify. The backend must run with `WEATHER_MODE=mock` for the agent to apply rain sent this way. |
| `orbis_weather_webhook.json` | **Webhook (n8n Cloud, no tunnel).** The backend calls out: every `N8N_SYNC_MINUTES` (default 30, first run 30 s after start) it `POST`s `{"now", "fetches"}` (the same rows as `/api/monitor/targets`) to `N8N_WEBHOOK_URL` with header `X-Monitor-Token`. Flow: Webhook `POST /webhook/orbis-weather` (Header Auth, so a wrong token gets 403 from n8n) → Split Out `body.fetches` → Open-Meteo per place (continues on error) → Detect changes → Respond to Webhook with `{"results": [{"trip_id", "environmental_data": {"weather": {"rain": {date: [[from, to]]}}}}], "skipped": [...]}`. Detect changes is stateless: every run returns the current windows for every trip day a forecast answered for (`[]` = dry); a failed or empty forecast is skipped, never read as rain or as dry. The backend passes each result to the agent in-process (`backend/app/monitor/n8n_bridge.py`); a repeat is `already_proposed` or `no_change`, never a second proposal. Spans: `n8n.sync` → `agent.update`. |
| `docker-compose.yml` | n8n 1.64.0 on :5678, reaching the backend on the host via `host.docker.internal`. |

Base URL: every workflow calls the backend at `http://host.docker.internal:8000` (the host as seen from the n8n
container). The URL expression is `$env.ORBIS_API_URL` with that address as the fallback, so it can be changed in
`docker-compose.yml` / `.env` without editing the JSON.

Secrets: no token, bot token or chat id is stored in the workflow JSON. The monitor token comes from n8n's
environment (`MONITOR_TOKEN`), the Telegram bot token from the n8n credential **Orbis Telegram bot**, and the chat id
from `TELEGRAM_CHAT_ID` in `monitor/n8n/.env` (git-ignored).

## Run

1. Backend, with a monitor token (any long random string; it must match n8n's):
   ```bash
   MONITOR_TOKEN=... RECOMMENDER_MODE=canned WEATHER_MODE=mock uvicorn backend.app.main:app --port 8000
   ```
   For the demo also set `MONITOR_LOOKAHEAD_HOURS=48`, so a trip that starts tomorrow is inside the look-ahead.
2. `monitor/n8n/.env` (git-ignored, never commit it):
   ```
   MONITOR_TOKEN=...
   TELEGRAM_CHAT_ID=...
   ```
3. Start n8n and import the workflows:
   ```bash
   cd monitor/n8n
   docker compose up -d
   docker compose exec n8n n8n import:workflow --separate --input=/workflows/
   ```
   `--separate` is needed: each file holds one workflow object (the shape the UI's "Import from file" takes), and
   without it n8n 1.64 expects an array and fails with `workflows.map is not a function`.
4. In the n8n UI (http://localhost:5678), create a Telegram credential named **Orbis Telegram bot** (bot token
   from @BotFather) and select it in the "Notify traveller" node of both monitor workflows and in the "Alert on
   Telegram" node of the watchdog. To use email instead, replace
   that node with a "Send Email" node; the message text is the same.
5. Activate "Orbis monitor (every 15 min)". For the demo, plan a trip starting tomorrow in the dashboard, then
   open "Orbis monitor demo" and click **Test workflow**: the dashboard shows the rain banner within 10 s (it polls
   proposals), and Telegram gets the message.

6. Activate "Orbis learning job (nightly 02:30 IST)" and "Orbis monitor watchdog (every 5 min)". The learning job
   needs the same `MONITOR_TOKEN`; the watchdog needs no token (the status route is public).

## Weather webhook setup (n8n Cloud, no tunnel for n8n)

n8n Cloud never calls the backend, so the backend needs no public address for n8n (phones still reach the app through
the tunnel in docs/DEPLOYMENT.md). Demo only: the backend runs with `WEATHER_MODE=mock` (see the top of this file).

1. In n8n Cloud, **Import from file** `orbis_weather_webhook.json`. It imports switched off.
2. Create a **Header Auth** credential named **Orbis monitor token**: name `X-Monitor-Token`, value = the backend's
   `MONITOR_TOKEN` (the same string, typed into n8n; never into the workflow JSON). Select it in the "From backend"
   node.
3. **Activate** the workflow. Only an active workflow answers on its Production URL.
4. Open the "From backend" node and copy its **Production URL** (`https://<your-instance>.app.n8n.cloud/webhook/orbis-weather`),
   not the Test URL (that one only answers while the editor is listening).
5. Backend `.env` (never committed):
   ```
   WEATHER_MODE=mock
   MONITOR_TOKEN=...                 # the same value as the n8n credential
   N8N_WEBHOOK_URL=...               # the Production URL from step 4
   N8N_SYNC_MINUTES=30               # optional
   ```
   Restart the backend; the log says `n8n sync started (every 30 min)`.
6. Check without waiting: `POST /api/monitor/n8n-sync` with header `X-Monitor-Token` answers
   `{sent, results, agent: [{trip_id, status}], error}`; `GET /api/monitor/n8n-sync/last` shows the last run.
   `error: "n8n webhook answered HTTP 403"` = the credential's value is not the backend's `MONITOR_TOKEN`;
   `HTTP 404` = the workflow is not active or the URL is the Test URL.

## Status

- **Weather webhook: not run against n8n Cloud yet.** The backend side and the Detect changes code run offline in
  `tests/monitor/test_n8n_bridge.py`, `test_n8n_idempotent.py` and `test_n8n_detect_changes.py` (the node's JS in
  Node with fake forecasts); a live n8n Cloud and Open-Meteo run has not been checked.
- **Imported, not run end to end.** The first four workflows import into n8n 1.64.0 (`import:workflow --separate`, checked
  8 Dec 2026 in a throwaway container) and `tests/monitor/test_n8n_flows.py` checks their structure (node names,
  connections, reachability, no secrets). They have not been executed against a live backend and Telegram yet.
- The message links to the app's home page; the dashboard has no link that opens one specific itinerary yet.
- Errors: a failing tick shows as a failed n8n execution; the backend logs and `GET /api/traces` (stage
  `monitor.tick`) say why. A missing or wrong token is HTTP 401; no token configured on the backend is HTTP 503.
