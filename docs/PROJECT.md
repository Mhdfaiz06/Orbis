# PROJECT.md — Concept

## Title
**Dynamic Smart Tourism Planner: An AI-Driven Adaptive Travel Guide** (codename *Orbis*)

## Problem
- Static itineraries ignore weather and closures; Kerala has flash floods, landslides and monsoon disruption.
- Generic LLM planners hallucinate places, hours and coordinates.
- Travellers have no automatic backup plan when something changes mid-trip.

## Solution
A mobile app backed by a pipeline that (1) fetches *verified* places, (2) ranks them semantically for the traveller,
(3) optimises a feasible schedule, and (4) monitors conditions and **re-plans with consent**.

## Objectives
1. Personalised itineraries from destination, dates, budget, interests, accessibility.
2. Recommend only places that exist in verified data (zero-hallucination grounding).
3. Optimise routes/time under opening-hours, budget and travel-time constraints.
4. Dynamically update plans on weather/closure/delay.
5. Reduce manual planning effort.

## Differentiators (research gap)
- POIs come from live open sources (OSM, Wikidata, Google Places), not static check-in datasets.
- Recommends a *whole validated trip set*, not just a "next POI".
- Continuous monitoring → impact analysis → automatic call to an optimiser (ALNS) → consent-gated update.

## SDG alignment
SDG 8, 9, 11, 12, 13.

## Users & scenarios
- Independent tourist in Munnar/Thekkady/Alleppey/Kochi. Scenario: 2-day trip, ₹ budget, likes nature + tea heritage;
  rain forecast at 14:00 → outdoor stops swapped for indoor/covered ones; user accepts; schedule updates.

## Modules (one line each)
1. **Data fetch** – OSM + Wikidata (+Google) → conflate → categorise → store/export.
2. **LLM recommender** – Gemini scores candidates on 6 components (4 LLM, 2 Python), validated.
3. **Scheduler** – TOPTW; constructive insertion → ALNS → local search; `schedule_trip`, `replan_trip`.
4. **Agentic monitor** – n8n polls weather/closures → LangGraph Impact Analyzer → replan request.
5. **Mobile app** – Flutter UI. 6. **Dashboard** – React observability of the "under the hood" flow.

## Success criteria (capstone)
- End-to-end demo on a real Kerala region with live-fetched data.
- Replan demonstrably preserves completed/locked visits and respects constraints.
- Every recommended place traceable to a source id.
- Measured: itinerary feasibility = 100 %, hallucinated-place rate = 0, replan latency reported.

## Team & guide
Mohammed Faiz (MGP23CS097), Lakshmi Krishna V R (MGP23CS088), Meenakshi Jeevan (MGP23CS093), Vinayak A S (MGP23CS144).
Guide: Dr. Pratheep Kumar, Saintgits College of Engineering.
