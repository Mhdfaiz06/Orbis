# Orbis monitor on n8n

n8n only schedules and notifies. All decisions are made by the backend (`backend/app/monitor/`): it checks conditions,
creates proposals and never changes an itinerary until the traveller accepts.

| File | What it does |
|---|---|
| `orbis_monitor.json` | Every 15 min: `POST /api/monitor/tick` (header `X-Monitor-Token`) → if `proposals_created` is not empty, fetch the pending proposals, keep the new ones, send each `reason` and `explanation` on Telegram with a link to the app. |
| `orbis_monitor_demo.json` | Manual trigger for the demo: sets mocked rain tomorrow 09:00–12:00 (`POST /api/monitor/mock-weather`, only when the backend runs with `WEATHER_MODE=mock`), then the same tick and notify steps. |
| `docker-compose.yml` | n8n 1.64.0 on :5678, reaching the backend on the host via `host.docker.internal`. |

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
   docker compose exec n8n n8n import:workflow --input=/workflows/orbis_monitor.json
   docker compose exec n8n n8n import:workflow --input=/workflows/orbis_monitor_demo.json
   ```
4. In the n8n UI (http://localhost:5678), create a Telegram credential named **Orbis Telegram bot** (bot token
   from @BotFather) and select it in the "Notify traveller" node of both workflows. To use email instead, replace
   that node with a "Send Email" node; the message text is the same.
5. Activate "Orbis monitor (every 15 min)". For the demo, plan a trip starting tomorrow in the dashboard, then
   open "Orbis monitor demo" and click **Test workflow**: the dashboard shows the rain banner within 30 s (it polls
   proposals), and Telegram gets the message.

## Status

- **Not run yet.** The workflow files were checked for structure (node names, connections, reachability) but have
  not been imported into a running n8n: Docker was installed on the build machine but its daemon was not running.
  First run may need small fixes to node parameters if n8n 1.64 reads them differently.
- The message links to the app's home page; the dashboard has no link that opens one specific itinerary yet.
- Errors: a failing tick shows as a failed n8n execution; the backend logs and `GET /api/traces` (stage
  `monitor.tick`) say why. A missing or wrong token is HTTP 401; no token configured on the backend is HTTP 503.
