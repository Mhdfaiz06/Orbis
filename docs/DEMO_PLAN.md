# DEMO_PLAN.md — Viable prototype

## Scope (what the demo must show)
A user plans a **2-day Munnar trip**, gets a grounded itinerary, then a **rain disruption** triggers a **consent-gated replan**, while a
**dashboard shows what's happening under the hood**.

**In:** Munnar region, OSM+Wikidata data (cached), Gemini ranking, ALNS schedule, simulated/real rain, replan, dashboard trace, Flutter UI (3 screens).
**Out (say "future work"):** other regions at scale, Google backfill, climate overlay, auth/payments, booking, push notifications.

## Minimum viable path (cut line)
1. **Must:** API returns valid itinerary + replan (curl/Swagger) → show dashboard trace.
2. **Should:** Flutter UI for plan + replan prompt.
3. **Could:** n8n/LangGraph triggering automatically (else the "Simulate rain" button calls the same endpoint — be honest it is simulated).

## Demo script (~7 min)
1. (30 s) Problem: static plans + hallucinating LLMs. Show architecture slide.
2. (60 s) Data: run/inspect fetch engine output — "every place has an OSM/Wikidata id"; show dedup count (raw → merged).
3. (90 s) App: enter Munnar, 2 days, ₹5000, interests nature+tea; get itinerary. Dashboard shows the stages lighting up (fetch → recommend → schedule) with timings and the score breakdown.
4. (30 s) Show "reason" per place and that all ids exist in the data (hallucination check = pass).
5. (90 s) Disruption: tap/trigger **rain at 14:00**. Dashboard: monitor → impact analyzer → replan proposal. App shows banner "Rain affects 2 stops — replan?" → Accept.
6. (60 s) Before/after map & diff: outdoor stops replaced; completed visit untouched; feasibility ✓.
7. (30 s) Results slide (metrics) + roadmap.

## Run
Backend only (canned + mock mode makes no network calls; run end-to-end on 2026-10-20 — not yet rehearsed with Wi-Fi physically off):
```bash
cp .env.example .env && pip install -r requirements.txt
bash scripts/demo_backend.sh     # starts uvicorn :8000, then plan -> simulate rain (proposal) -> accept -> traces
```
The script defaults to `RECOMMENDER_MODE=canned WEATHER_MODE=mock` and uses `data/munnar_pois.json` if it exists, otherwise the
curated sample `recommender/data/pois.json` (14 hand-entered Munnar places). Live Gemini: `RECOMMENDER_MODE=live bash scripts/demo_backend.sh`.

Manual:
```bash
python -m fetch_engine.pipeline --region munnar --out data/munnar_pois.json   # needs internet once (Overpass/Wikidata); add --llm for Gemini categorisation
RECOMMENDER_MODE=canned WEATHER_MODE=mock uvicorn backend.app.main:app --port 8000   # API + trace gateway; Swagger at /docs
```
Not built yet (later prompts): dashboard `(cd dashboard && npm i && npm run dev)` on :5173; Flutter `flutter run --dart-define=API=http://<laptop-ip>:8000`.
With the sample data the rain diff is removals only (its one spare indoor place is used on day 2); fetched data with more indoor POIs gives swaps.

## Fallbacks
| Risk | Fallback |
|---|---|
| No internet | `--offline` cached POIs; mock weather switch |
| Gemini down/slow | `RECOMMENDER_MODE=canned` (rule-based ranking, same validator) |
| Flutter device issue | web build / emulator / screen recording |
| n8n not ready | "Simulate rain" button → same `/api/replan` |
| Bad POI data on stage | curated overrides file for the ~15 headline places |

## Acceptance checklist
- [ ] Plan generated in < 15 s; replan in < 5 s.
- [ ] All itinerary POIs ∈ fetched data; opening hours respected; budget ≤ limit.
- [ ] Replan keeps completed/locked visits; changes shown as a diff.
- [ ] Dashboard shows ≥ 5 stages with latency and a failure case (e.g., LLM invalid output rejected).
- [ ] Rehearsed twice, backup recording saved.
