# Orbis Evaluation Report

Offline stop-closure evaluation over **30 trials** (`seed=0`, `ALNS_ITERATIONS=30`, `RECOMMENDER_MODE=canned`, `WEATHER_MODE=mock`, `ROUTING_MODE=haversine`, POIs from `recommender/data/pois.json`). All 30 trials completed and are included without filtering.

## Headline Numbers (Poster)

- **Repair stop stability**: **90.9%** of original stops preserved (vs **90.3%** when replanning from scratch).
- **Plan value retained after closure**: **92.0%** of baseline recommendation value kept by repair.
- **Repaired plan feasibility**: **100.0%** feasible across all 30 closure trials.

## Closure Replanning: Repair vs Replan-from-Scratch

| Strategy | Stability (mean) | Stability (median) | Value Retained | Value After (mean) | Travel Min (mean) | Stops After (mean) | Feasible |
|---|---:|---:|---:|---:|---:|---:|---:|
| Local Repair (`/api/replan`) | 90.9% | 90.9% | 92.0% | 65.13 | 147.5 | 10.30 | 100.0% |
| Replan from Scratch (`/api/plan`) | 90.3% | 90.9% | 93.4% | 66.23 | 141.5 | 10.43 | 100.0% |

### Plain-English Interpretation

- Repair loses on total plan value by 1.10 points on average compared to replanning from scratch (mean 65.13 vs 66.23), because repair locks the pre-disruption prefix and other days while from-scratch replanning can reshuffle the entire multi-day itinerary.
- On itinerary stability, repair retains **+0.6 percentage points** more of the traveller's original stops than replanning from scratch (90.9% vs 90.3%), avoiding unnecessary churn across unaffected days.
- Repaired routes average **147.5 min** of travel (+6.0 min vs from-scratch) with **10.30** stops per trip and **100.0%** constraint feasibility.

## ALNS Iteration Tuning (5 trials, seed=0)

| `ALNS_ITERATIONS` | Mean Value | Mean Score | Mean Travel (min) | Mean Stops | Feasible Rate |
|---:|---:|---:|---:|---:|---:|
| 30 | 70.80 | 75.44 | 157.8 | 11.20 | 100.0% |
| 100 | 70.80 | 75.47 | 156.8 | 11.20 | 100.0% |
| 300 | 71.60 | 76.23 | 157.6 | 11.20 | 100.0% |
| 1000 | 71.60 | 76.23 | 157.6 | 11.20 | 100.0% |

**Chosen `ALNS_ITERATIONS`: `300`** — Smallest budget within 1% of peak score (76.23) and value (71.60) without plateau overhead.

## Offline vs Recorded Ranking Ablation (3-day Munnar)

| Mode | Candidate Pool | Days | Stops | Plan Value | Travel (min) | Feasible |
|---|---:|---:|---:|---:|---:|---:|
| Recorded Live Ranking (docs/examples/plan_response_munnar_3day.json) | 190 | 3 | 16 | 120.00 | 283 | True |
| Offline Canned Ranking (recommender/data/pois.json) | 14 | 3 | 12 | 83.00 | 145 | True |

> Note: The recorded live fixture was generated against the untracked 190-POI OSM/Wikidata Munnar export with cached OSRM road times, whereas the offline harness uses the tracked 14-POI recommender/data/pois.json pool (with data/overrides/munnar.json) and Haversine x1.4 travel times; POI IDs and candidate pools therefore differ.

## Limits

These results cover Munnar only, evaluate simulated full-day stop closures rather than live user disruptions, and rely on offline `canned` ranking over the tracked 14-POI pool with Haversine x1.4 travel estimates rather than live Gemini calls or live OSRM road queries.
