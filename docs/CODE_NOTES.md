# Code notes

The explanatory comments and docstrings were stripped from the Python source on the
`feature/day-planner-ui` branch to keep the code lean. They are kept here instead,
so the reasoning behind the code isn't lost.

- Grouped by file, then by function/class (module-level notes come first).
- Each heading links to the symbol's **current** location (`file:line`).
- `>` blocks are the former docstrings. Bullets are the former `#` comments, each followed by
  the code line (↳) it annotated.
- Generated from `git show HEAD:<file>` against the working tree on 2026-10-27
  (159 docstrings, 720 comment lines, 67 files). If the code
  changes later, these line numbers drift; the symbol names stay the reliable pointer.

## Files

- [`backend/app/api/routes.py`](#backendappapiroutespy)
- [`backend/app/config.py`](#backendappconfigpy)
- [`backend/app/main.py`](#backendappmainpy)
- [`backend/app/observability.py`](#backendappobservabilitypy)
- [`backend/app/scheduling/constraints.py`](#backendappschedulingconstraintspy)
- [`backend/app/scheduling/models.py`](#backendappschedulingmodelspy)
- [`backend/app/scheduling/phase1/clustering.py`](#backendappschedulingphase1clusteringpy)
- [`backend/app/scheduling/phase1/initial_solution.py`](#backendappschedulingphase1initial_solutionpy)
- [`backend/app/scheduling/phase1/insertion.py`](#backendappschedulingphase1insertionpy)
- [`backend/app/scheduling/phase2/alns.py`](#backendappschedulingphase2alnspy)
- [`backend/app/scheduling/phase2/destroy.py`](#backendappschedulingphase2destroypy)
- [`backend/app/scheduling/phase2/local_search.py`](#backendappschedulingphase2local_searchpy)
- [`backend/app/scheduling/phase2/repair.py`](#backendappschedulingphase2repairpy)
- [`backend/app/scheduling/scheduler.py`](#backendappschedulingschedulerpy)
- [`backend/app/scheduling/scoring.py`](#backendappschedulingscoringpy)
- [`backend/app/scheduling/travel.py`](#backendappschedulingtravelpy)
- [`backend/app/schemas/__init__.py`](#backendappschemas__init__py)
- [`backend/app/services/itinerary_store.py`](#backendappservicesitinerary_storepy)
- [`backend/app/services/pipeline.py`](#backendappservicespipelinepy)
- [`backend/app/services/planner.py`](#backendappservicesplannerpy)
- [`backend/app/services/poi_repository.py`](#backendappservicespoi_repositorypy)
- [`backend/app/services/routing.py`](#backendappservicesroutingpy)
- [`backend/app/services/weather.py`](#backendappservicesweatherpy)
- [`fetch_engine/config.py`](#fetch_engineconfigpy)
- [`fetch_engine/db.py`](#fetch_enginedbpy)
- [`fetch_engine/dedup.py`](#fetch_enginededuppy)
- [`fetch_engine/enrichment/llm_categorize.py`](#fetch_engineenrichmentllm_categorizepy)
- [`fetch_engine/export.py`](#fetch_engineexportpy)
- [`fetch_engine/filters.py`](#fetch_enginefilterspy)
- [`fetch_engine/http.py`](#fetch_enginehttppy)
- [`fetch_engine/models.py`](#fetch_enginemodelspy)
- [`fetch_engine/pipeline.py`](#fetch_enginepipelinepy)
- [`fetch_engine/sources/google_source.py`](#fetch_enginesourcesgoogle_sourcepy)
- [`fetch_engine/sources/osm_source.py`](#fetch_enginesourcesosm_sourcepy)
- [`fetch_engine/sources/wikidata_source.py`](#fetch_enginesourceswikidata_sourcepy)
- [`recommender/canned.py`](#recommendercannedpy)
- [`recommender/main.py`](#recommendermainpy)
- [`recommender/prompt.py`](#recommenderpromptpy)
- [`recommender/recommendation.py`](#recommenderrecommendationpy)
- [`recommender/scoring.py`](#recommenderscoringpy)
- [`recommender/service.py`](#recommenderservicepy)
- [`recommender/shortlist.py`](#recommendershortlistpy)
- [`recommender/validator.py`](#recommendervalidatorpy)
- [`tests/backend/conftest.py`](#testsbackendconftestpy)
- [`tests/backend/test_adapter.py`](#testsbackendtest_adapterpy)
- [`tests/backend/test_api.py`](#testsbackendtest_apipy)
- [`tests/backend/test_lunch.py`](#testsbackendtest_lunchpy)
- [`tests/backend/test_recommender_service.py`](#testsbackendtest_recommender_servicepy)
- [`tests/backend/test_replan.py`](#testsbackendtest_replanpy)
- [`tests/backend/test_routing.py`](#testsbackendtest_routingpy)
- [`tests/backend/test_selection_api.py`](#testsbackendtest_selection_apipy)
- [`tests/backend/test_weather.py`](#testsbackendtest_weatherpy)
- [`tests/recommender/test_api.py`](#testsrecommendertest_apipy)
- [`tests/recommender/test_empty_recommendations.py`](#testsrecommendertest_empty_recommendationspy)
- [`tests/recommender/test_selection.py`](#testsrecommendertest_selectionpy)
- [`tests/recommender/test_shortlist.py`](#testsrecommendertest_shortlistpy)
- [`tests/recommender/test_validator.py`](#testsrecommendertest_validatorpy)
- [`tests/test_clustering.py`](#teststest_clusteringpy)
- [`tests/test_fetch_engine.py`](#teststest_fetch_enginepy)
- [`tests/test_local_search.py`](#teststest_local_searchpy)
- [`tests/test_phase1_dummy.py`](#teststest_phase1_dummypy)
- [`tests/test_phase1_multiday.py`](#teststest_phase1_multidaypy)
- [`tests/test_phase1_stress.py`](#teststest_phase1_stresspy)
- [`tests/test_phase2_alns.py`](#teststest_phase2_alnspy)
- [`tests/test_phase2_destroy.py`](#teststest_phase2_destroypy)
- [`tests/test_phase2_repair.py`](#teststest_phase2_repairpy)
- [`tests/test_scheduler_e2e.py`](#teststest_scheduler_e2epy)

---

## `backend/app/api/routes.py`

### [`_http_error`](../backend/app/api/routes.py#L133) — `backend/app/api/routes.py:133`

- LLM / upstream failure (e.g. Gemini unreachable, key missing).  
  ↳ `return HTTPException(502, str(e))`

---

## `backend/app/config.py`

### Module — [backend/app/config.py](../backend/app/config.py)

- Default day start point: Munnar town centre (same as the shortlist centre).  
  ↳ `DEFAULT_START = (10.0889, 77.0595)`

### [`Settings`](../backend/app/config.py#L46) — `backend/app/config.py:46`

- Explicit POI file; when unset, data/<region>_pois.json is used.  
  ↳ `poi_data_file: Optional[Path]`
- none (fail with 502) or canned (labelled canned_fallback)  
  ↳ `recommender_fallback: str`
- RECOMMENDER_CACHE=1: reuse live Gemini replies in memory (demo setting)  
  ↳ `recommender_cache: bool`
- osrm | haversine (backend/app/services/routing.py)  
  ↳ `routing_mode: str`
- (lat, lon) used as each day's origin when the request gives none.  
  ↳ `start_location: tuple[float, float]`
- Daily lunch break "HH:MM" and length; LUNCH_MINUTES=0 disables it.  
  ↳ `lunch_start: str`

---

## `backend/app/main.py`

### [`create_app`](../backend/app/main.py#L16) — `backend/app/main.py:16`

- The day-planner page (dashboard/, Vite dev server) calls the API from another origin.  
  ↳ `origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173`

---

## `backend/app/observability.py`

### Module — [backend/app/observability.py](../backend/app/observability.py)

> Trace spans for the pipeline (docs/MONITORING.md).
>
>     with span("recommend.llm", input={...}) as s:
>         ...
>         s.output = {...}
>
> Spans go into an in-memory ring buffer (TraceStore) that backs
> GET /api/traces and WS /ws/traces. Recording a span must never break
> the request: failures are logged with a stack trace and the pipeline
> continues. Exceptions raised by the wrapped code are recorded as
> status=error and re-raised unchanged.

### [`TraceStore.add`](../backend/app/observability.py#L90) — `backend/app/observability.py:90`

- The subscriber's event loop has closed; drop it.  
  ↳ `logger.warning("Dropping trace subscriber with a closed event loop.")`

---

## `backend/app/scheduling/constraints.py`

### [`find_feasible_arrival_time`](../backend/app/scheduling/constraints.py#L45) — `backend/app/scheduling/constraints.py:45`

> Determine the earliest feasible arrival time at a POI.
>
> If the POI is currently closed but opens later the same day,
> waiting until the next opening window is allowed.
>
> Returns:
>     A feasible arrival datetime, or None if no window
>     is available that day.

- No opening-window information means we assume the POI is available throughout the scheduling period.  
  ↳ `if not poi.opening_windows:`
- Already inside the window.  
  ↳ `if window_start <= arrival_time <= window_end:`
- Arrived before opening.  
  ↳ `if arrival_time < window_start:`
- All windows have already ended.  
  ↳ `return None`

### [`after_lunch`](../backend/app/scheduling/constraints.py#L90) — `backend/app/scheduling/constraints.py:90`

> Earliest arrival after leaving at `depart`, such that neither the
> travel leg nor the visit overlaps the lunch break (if any).

- set off after lunch  
  ↳ `return end + timedelta(minutes=travel_minutes)`
- arrive, have lunch, then visit  
  ↳ `return max(arrival, end)`

### [`check_visit_time_feasibility`](../backend/app/scheduling/constraints.py#L108) — `backend/app/scheduling/constraints.py:108`

> Check whether a POI can be visited at the proposed time.
>
> Returns:
>     (feasible, actual_arrival_time, reason)

- Waiting for an opening window may push the visit into lunch.  
  ↳ `if feasible_arrival is not None:`
- Trip/day ending constraint.  
  ↳ `trip_end = combine_date_time(`
- Make sure the visit itself fits inside at least one opening window.  
  ↳ `if poi.opening_windows:`

### [`check_weather_constraint`](../backend/app/scheduling/constraints.py#L187) — `backend/app/scheduling/constraints.py:187`

> Check whether the POI is suitable for the current weather.

### [`check_accessibility_constraint`](../backend/app/scheduling/constraints.py#L206) — `backend/app/scheduling/constraints.py:206`

> Check accessibility requirements.
>
> None means that accessibility information is unknown.
> We do not automatically treat unknown as inaccessible.

### [`check_reservation_constraint`](../backend/app/scheduling/constraints.py#L232) — `backend/app/scheduling/constraints.py:232`

> Check reservation and capacity requirements.

- Unknown availability is treated conservatively.  
  ↳ `if poi.reservation_available is None:`

### [`check_budget_constraint`](../backend/app/scheduling/constraints.py#L265) — `backend/app/scheduling/constraints.py:265`

> Check whether adding a POI would exceed the trip budget.

### [`check_duplicate_constraint`](../backend/app/scheduling/constraints.py#L292) — `backend/app/scheduling/constraints.py:292`

> Prevent the same POI from being scheduled twice
> in the same route.

### [`can_remove_poi`](../backend/app/scheduling/constraints.py#L307) — `backend/app/scheduling/constraints.py:307`

> Determine whether a scheduled visit may be removed.
>
> Mandatory and locked visits are protected from ALNS
> destruction operators.

### [`calculate_candidate_visit`](../backend/app/scheduling/constraints.py#L329) — `backend/app/scheduling/constraints.py:329`

> Determine whether a candidate POI can be appended to
> the current route.
>
> This function considers:
>
>     - travel time
>     - travel distance
>     - opening hours
>     - visit duration
>     - daily time limit

- Find the earliest time at which the candidate can actually be visited.  
  ↳ `feasible, actual_arrival, reason = (`

### [`check_candidate`](../backend/app/scheduling/constraints.py#L401) — `backend/app/scheduling/constraints.py:401`

> Run all relevant hard constraints for a candidate POI.
>
> Returns:
>
>     feasible
>     proposed Visit
>     list of constraint violations

- If any hard constraint has already failed, there is no need to calculate the visit.  
  ↳ `if violations:`

### [`validate_route`](../backend/app/scheduling/constraints.py#L483) — `backend/app/scheduling/constraints.py:483`

> Validate an already-created route.
>
> This is useful after Phase 1, after ALNS repair,
> and after local search.

### [`validate_itinerary`](../backend/app/scheduling/constraints.py#L555) — `backend/app/scheduling/constraints.py:555`

> Validate every daily route in a complete itinerary.

---

## `backend/app/scheduling/models.py`

### [`TimeWindow`](../backend/app/scheduling/models.py#L62) — `backend/app/scheduling/models.py:62`

> A period during which a POI can be visited.
>
> Example:
>     09:00 - 18:00

### [`Location`](../backend/app/scheduling/models.py#L79) — `backend/app/scheduling/models.py:79`

> Geographic location of a POI.
>
> Latitude and longitude are sufficient for the initial
> travel-matrix implementation. A routing service can later
> replace the estimated travel calculation.

### [`POI`](../backend/app/scheduling/models.py#L91) — `backend/app/scheduling/models.py:91`

> Point of Interest.
>
> This is the main object passed from the data-injection
> layer to the scheduling engine.

- Multiple windows are supported.  
  ↳ `opening_windows: list[TimeWindow] = field(default_factory=list)`
- Example: 09:00-12:00 14:00-18:00  
  ↳ `opening_windows: list[TimeWindow] = field(default_factory=list)`
- Days on which the POI operates. 0 = Monday ... 6 = Sunday  
  ↳ `operating_days: set[int] = field(`
- User explicitly requested this POI.  
  ↳ `is_mandatory: bool = False`
- A POI that should preferably remain fixed during replanning.  
  ↳ `is_locked: bool = False`
- Accessibility information.  
  ↳ `wheelchair_accessible: Optional[bool] = None`
- Data freshness timestamp.  
  ↳ `last_updated: Optional[datetime] = None`

### [`POI.is_open_on`](../backend/app/scheduling/models.py#L163) — `backend/app/scheduling/models.py:163`

> Check whether the POI operates on the given weekday.

### [`POI.is_open_at`](../backend/app/scheduling/models.py#L166) — `backend/app/scheduling/models.py:166`

> Check whether a POI can be visited at a particular
> date and time.

### [`POI.is_weather_suitable`](../backend/app/scheduling/models.py#L178) — `backend/app/scheduling/models.py:178`

> Check whether the POI is suitable for the current
> weather condition.

### [`TravelInfo`](../backend/app/scheduling/models.py#L188) — `backend/app/scheduling/models.py:188`

> Travel information between two locations.
>
> The first implementation can use Haversine distance and
> estimated travel time.
>
> Later this can contain values obtained from a routing API.

- Whether this value came from a real routing service rather than an estimate.  
  ↳ `is_estimated: bool = True`
- Optional traffic information.  
  ↳ `traffic_factor: Optional[float] = None`

### [`TripRequest`](../backend/app/scheduling/models.py#L208) — `backend/app/scheduling/models.py:208`

> User's travel requirements.
>
> This is the main input from the LLM / user-requirement
> module to the scheduling module.

- Daily break (e.g. lunch): no travel or visit may overlap it.  
  ↳ `lunch_start: Optional[time] = None`
- If true, the route should return to the starting location.  
  ↳ `return_to_start: bool = True`

### [`Visit`](../backend/app/scheduling/models.py#L268) — `backend/app/scheduling/models.py:268`

> A POI after it has been scheduled into an itinerary.
>
> POI = static information.
>
> Visit = scheduled occurrence of that POI.

- Useful for ALNS / replanning.  
  ↳ `locked: bool = False`

### [`Route`](../backend/app/scheduling/models.py#L299) — `backend/app/scheduling/models.py:299`

> Ordered sequence of visits for one day.

### [`Itinerary`](../backend/app/scheduling/models.py#L325) — `backend/app/scheduling/models.py:325`

> Complete multi-day travel plan.

- Useful for Phase 2.  
  ↳ `version: int = 1`

### [`Disruption`](../backend/app/scheduling/models.py#L350) — `backend/app/scheduling/models.py:350`

> Represents something that requires Phase 2 replanning.
>
> Examples:
>     - POI closed
>     - bad weather
>     - user changes preference
>     - delay
>     - budget change
>     - traffic increase

### [`SchedulingResult`](../backend/app/scheduling/models.py#L371) — `backend/app/scheduling/models.py:371`

> Output returned by the scheduling engine.

---

## `backend/app/scheduling/phase1/clustering.py`

### Module — [backend/app/scheduling/phase1/clustering.py](../backend/app/scheduling/phase1/clustering.py)

> Cluster-first day assignment for multi-day trips.
>
> Places are split into one group per day with capacitated k-medoids on
> the travel matrix (minutes, both directions averaged), so each day
> covers one compact area and no day gets far more places than the
> others. Deterministic: farthest-first seeding, ties broken by POI id.

- Refinement rounds of assign -> update medoids.  
  ↳ `MAX_ROUNDS = 8`
- A leftover joins a day only if one of its stops is this close (minutes).  
  ↳ `MAX_DETOUR_MINUTES = 40`
- nearest_day() result for a place that is too far from every day.  
  ↳ `TOO_FAR = -1`

### [`cluster_by_day`](../backend/app/scheduling/phase1/clustering.py#L28) — `backend/app/scheduling/phase1/clustering.py:28`

- Multi-start: every place as the first seed (then farthest-first); keep the grouping with the lowest total travel to its medoids.  
  ↳ `best: tuple[float, list[list[POI]]] = (math.inf, [])`

### [`_refine`](../backend/app/scheduling/phase1/clustering.py#L71) — `backend/app/scheduling/phase1/clustering.py:71`

- Regret order: places that lose most by missing their nearest group go first.  
  ↳ `def regret(p: POI) -> tuple:`

### [`nearest_day`](../backend/app/scheduling/phase1/clustering.py#L104) — `backend/app/scheduling/phase1/clustering.py:104`

> Day whose scheduled stops are closest to `poi`; None if every day is
> empty, TOO_FAR if the closest stop is more than max_minutes away.

---

## `backend/app/scheduling/phase1/initial_solution.py`

### [`create_empty_route`](../backend/app/scheduling/phase1/initial_solution.py#L30) — `backend/app/scheduling/phase1/initial_solution.py:30`

> Create an empty route for one day.

### [`find_poi`](../backend/app/scheduling/phase1/initial_solution.py#L36) — `backend/app/scheduling/phase1/initial_solution.py:36`

> Find a POI by ID.

### [`order_candidates`](../backend/app/scheduling/phase1/initial_solution.py#L49) — `backend/app/scheduling/phase1/initial_solution.py:49`

> Prepare candidate POIs.
>
> Mandatory POIs receive priority.
>
> Within each group, higher preference comes first.
>
> This ordering is only a search heuristic.
> Actual route position is determined by insertion.py.

### [`insert_mandatory_pois`](../backend/app/scheduling/phase1/initial_solution.py#L81) — `backend/app/scheduling/phase1/initial_solution.py:81`

> Insert mandatory POIs into a route.
>
> A mandatory POI is never silently discarded.
>
> If it cannot fit into the current route, its ID is
> returned as a violation.

- Explicit user-requested POIs get priority.  
  ↳ `mandatory_pois.sort(`

### [`insert_optional_pois`](../backend/app/scheduling/phase1/initial_solution.py#L139) — `backend/app/scheduling/phase1/initial_solution.py:139`

> Greedily insert optional POIs (stopping at max_visits, if given).
>
> Every candidate insertion is evaluated against the
> complete current route.
>
> The algorithm does NOT simply append the POI at the end.
> insertion.py evaluates possible positions.

- No feasible/improving candidate remains.  
  ↳ `if selected_poi is None:`

### [`build_daily_route`](../backend/app/scheduling/phase1/initial_solution.py#L190) — `backend/app/scheduling/phase1/initial_solution.py:190`

> Construct the initial solution for one day.
>
> Mandatory POIs are inserted first.
>
> Optional POIs are then inserted using the best feasible
> insertion position.

### [`build_initial_itinerary`](../backend/app/scheduling/phase1/initial_solution.py#L249) — `backend/app/scheduling/phase1/initial_solution.py:249`

> Build a multi-day initial itinerary.
>
> Phase 1 strategy:
>
> 1. Create an empty route for every trip day.
> 2. Identify all mandatory POIs.
> 3. For each mandatory POI, try inserting it into EVERY
>    available trip day.
> 4. Select the best feasible day and insertion position.
> 5. Never discard a mandatory POI simply because it does
>    not fit on the current day.
> 6. After mandatory POIs are distributed, fill the remaining
>    capacity with optional POIs.
> 7. Validate every day independently.
> 8. Report mandatory POIs that could not fit anywhere.
>
> This provides a stronger multi-day starting solution for
> Phase 2 ALNS.

- STEP 1 Create an empty route for every day.  
  ↳ `for day in range(`
- STEP 2 Separate mandatory and optional POIs.  
  ↳ `mandatory_ids = set(`
- Explicit user must-visit POIs get priority.  
  ↳ `mandatory_pois.sort(`
- STEP 3 DISTRIBUTE MANDATORY POIs ACROSS DAYS  
  ↳ `unscheduled_mandatory: list[str] = []`
- Try EVERY available day.  
  ↳ `for day in range(`
- Create a request representing this particular day.  
  ↳ `day_request = TripRequest(`
- Try inserting this mandatory POI into every possible position of this day's route.  
  ↳ `(`
- This day cannot accommodate the POI.  
  ↳ `if candidate_route is None:`
- First feasible day.  
  ↳ `if best_route is None:`
- Prefer the better feasible insertion.  
  ↳ `if (`
- Assign the mandatory POI to the best day.  
  ↳ `if (`
- IMPORTANT:  
  ↳ `unscheduled_mandatory.append(`
- Do NOT silently remove the mandatory POI.  
  ↳ `unscheduled_mandatory.append(`
- We tried every available day and no feasible position was found.  
  ↳ `unscheduled_mandatory.append(`
- STEP 4 FILL REMAINING CAPACITY WITH OPTIONAL POIs  
  ↳ `days = request.number_of_days`
- Cluster-first: one compact group of places per day (capacitated k-medoids on travel time). Days that already hold a must-visit take the nearest group. Pass 1 fills each day from its group; pass 2 offers each leftover to the day whose stops are nearest; pass 3 to any day with room. Passes 2-3 need a stop within MAX_DETOUR_MINUTES (far stragglers are dropped). At most ceil(n/days)+1 stops per day.  
  ↳ `days = request.number_of_days`
- Remove POIs that have already been scheduled.  
  ↳ `scheduled_ids = set(`
- STEP 5 VALIDATE EACH DAY  
  ↳ `all_violations: list[str] = []`
- STEP 6 REPORT MANDATORY POIs THAT FIT NOWHERE  
  ↳ `for poi_id in unscheduled_mandatory:`
- STEP 7 CALCULATE ITINERARY TOTALS  
  ↳ `itinerary.total_cost = sum(`

---

## `backend/app/scheduling/phase1/insertion.py`

### [`rebuild_route`](../backend/app/scheduling/phase1/insertion.py#L30) — `backend/app/scheduling/phase1/insertion.py:30`

> Rebuild a route from an ordered list of POIs.
>
> Every visit is recalculated because changing the order can
> change:
>
>     - travel time
>     - arrival time
>     - waiting time
>     - departure time
>     - opening-window feasibility
>
> Returns None if the sequence cannot be scheduled.

- First stop: travel from the start location when the matrix has it.  
  ↳ `travel_time, travel_distance = start_leg(request, poi.id, travel_matrix)`
- (v1, 2026-11-02) The per-visit timing now lives in `place_visit` (same rules: start leg, lunch, opening
  windows, daily end, plus `closed_dates` and `TripRequest.weather_windows`); `rebuild_route` loops over it.
  `rebuild_route_detailed` also returns *why* a visit failed (`closes_before_arrival`, `day_window_exceeded`, ...),
  which the edit ops turn into violations. The unused `check_candidate` call inside the loop was removed.
- Waiting for the window may push the visit into lunch (and, with weather windows, past a rain window).

### [`update_route_totals`](../backend/app/scheduling/phase1/insertion.py#L169) — `backend/app/scheduling/phase1/insertion.py:169`

> Recalculate cached route totals. `total_cost` = entry cost x `group_size` (KNOWN_ISSUES #17, v1).

### [`generate_insertion_positions`](../backend/app/scheduling/phase1/insertion.py#L193) — `backend/app/scheduling/phase1/insertion.py:193`

> Generate every possible position where a new POI can
> be inserted.
>
> Example:
>
>     A → B → C
>
> Positions:
>
>     0: X → A → B → C
>     1: A → X → B → C
>     2: A → B → X → C
>     3: A → B → C → X

### [`try_insertion`](../backend/app/scheduling/phase1/insertion.py#L205) — `backend/app/scheduling/phase1/insertion.py:205`

> Try inserting a POI at a specific position.
>
> Returns:
>
>     (new_route, insertion_score)
>
> or:
>
>     (None, -inf)
>
> when the insertion is infeasible.

- Create a temporary visit object.  
  ↳ `temporary_visit = Visit(`
- Timing will be recalculated by rebuild_route().  
  ↳ `temporary_visit = Visit(`
- Check mandatory constraints and candidate constraints.  
  ↳ `candidate_valid, _, violations = check_candidate(`
- The complete rebuilt route is now the source of truth.  
  ↳ `candidate_valid, _, violations = check_candidate(`

### [`find_best_insertion`](../backend/app/scheduling/phase1/insertion.py#L290) — `backend/app/scheduling/phase1/insertion.py:290`

> Test every possible insertion position.
>
> Returns:
>
>     best_route
>     best_score_delta
>     best_position

### [`insert_best_candidate`](../backend/app/scheduling/phase1/insertion.py#L330) — `backend/app/scheduling/phase1/insertion.py:330`

> Find the best POI and the best position for inserting it
> into the current route.
>
> This is the main Phase 1 greedy insertion operation.

---

## `backend/app/scheduling/phase2/alns.py`

### [`ALNSConfig`](../backend/app/scheduling/phase2/alns.py#L54) — `backend/app/scheduling/phase2/alns.py:54`

> Configuration for ALNS.

### [`ALNSResult`](../backend/app/scheduling/phase2/alns.py#L111) — `backend/app/scheduling/phase2/alns.py:111`

> Result returned by ALNS.

- Additional information useful for debugging/live replanning.  
  ↳ `final_temperature: float = 0.0`

### [`ALNSResult.__iter__`](../backend/app/scheduling/phase2/alns.py#L150) — `backend/app/scheduling/phase2/alns.py:150`

> Compatibility iterator.
>
> Allows:
>
>     route, score, destroy_weights, repair_weights = result
>
> while normal callers can continue using:
>
>     result.best_route
>     result.best_score
>     ...

### [`_copy_route`](../backend/app/scheduling/phase2/alns.py#L182) — `backend/app/scheduling/phase2/alns.py:182`

> Copy Route without cloning Visit objects.
>
> Visit objects are deliberately preserved because locked,
> completed and other state flags belong to those objects.

### [`_normalize_validation_result`](../backend/app/scheduling/phase2/alns.py#L246) — `backend/app/scheduling/phase2/alns.py:246`

> Normalize different possible validate_route return formats.
>
> Supported examples:
>
>     (True, [])
>     (False, ["..."])
>     object(feasible=True, violations=[])
>     ["violation"]
>     True
>     False
>
> Defensive handling is intentionally included because the
> scheduling layers may evolve independently.

- Standard form:  
  ↳ `if len(result) == 2:`
- (feasible, violations)  
  ↳ `if len(result) == 2:`
- Compatibility:  
  ↳ `if len(result) == 3:`
- Some versions may return:  
  ↳ `if len(result) == 3:`
- (feasible, violations, metadata)  
  ↳ `if len(result) == 3:`
- Compatibility:  
  ↳ `if len(result) >= 4:`
- (feasible, violations, ..., ...)  
  ↳ `if len(result) >= 4:`

### [`_should_replace_best`](../backend/app/scheduling/phase2/alns.py#L580) — `backend/app/scheduling/phase2/alns.py:580`

- Same objective value.  
  ↳ `if (`
- If the route is structurally different, occasionally keep it as the best representative to preserve diversification.  
  ↳ `if (`
- Equal-score alternatives are valuable in itinerary search: they represent different orderings/neighborhoods even when the scalar objective is identical. Use the configured value as the minimum, with a stronger probability for structural diversification. This affects only equal-score best updates.  
  ↳ `effective_probability = max(`

### [`run_alns`](../backend/app/scheduling/phase2/alns.py#L682) — `backend/app/scheduling/phase2/alns.py:682`

> Execute ALNS.
>
> The algorithm is intentionally defensive because Phase 2
> receives solutions produced by Phase 1 and may also be called
> during live replanning.

- IMPORTANT  
  ↳ `if (`
- We do NOT immediately crash on an infeasible initial route.  
  ↳ `if (`
- This allows ALNS repair to recover missing mandatory POIs or a partially feasible route.  
  ↳ `if (`
- Only a feasible route can become the official best.  
  ↳ `if initial_feasible:`
- A failed operator must not destroy the entire ALNS run.  
  ↳ `destroy_stats[`
- Shuffle the candidate evaluation order for each ALNS iteration. This does not change feasibility or the objective, but it breaks deterministic tie ordering and gives different random seeds genuinely different neighborhoods. The same seed remains reproducible.  
  ↳ `repair_candidates = list(candidates)`
- Some lower-level scheduling components may encounter a malformed/partial candidate while a route is being rebuilt (for example during a constrained insertion). ALNS must reject that candidate rather than aborting the entire search.  
  ↳ `try:`
- Prefer the score already calculated by repair if it is usable. Otherwise fall back to the route's stored score.  
  ↳ `try:`
- NaN  
  ↳ `if fallback_score != fallback_score:`
- FALLBACK IF NO FEASIBLE CANDIDATE WAS FOUND  
  ↳ `if best is None:`
- Current route may still be infeasible. Return it transparently rather than pretending success.  
  ↳ `best = _copy_route(`
- Recalculate objective one final time.  
  ↳ `best_score = _calculate_score(`

### [`apply_alns`](../backend/app/scheduling/phase2/alns.py#L1417) — `backend/app/scheduling/phase2/alns.py:1417`

> Public ALNS dispatcher.
>
> This intentionally delegates to run_alns so there is only
> one implementation of the search loop.

---

## `backend/app/scheduling/phase2/destroy.py`

### Module — [backend/app/scheduling/phase2/destroy.py](../backend/app/scheduling/phase2/destroy.py)

> ALNS Destroy Operators
> ======================
>
> Phase 2 of the tour-planning scheduler.
>
> Destroy operators remove a configurable subset of removable
> visits from an existing route/itinerary so that the repair
> operators can rebuild that part of the solution.
>
> Important design rules
> ----------------------
>
> 1. Locked visits are never removed.
> 2. Mandatory POIs are protected by default.
> 3. Completed visits are never removed.
> 4. Random removal provides exploration.
> 5. Worst removal considers objective contribution rather
>    than simply removing low LLM-score POIs.
> 6. Related removal considers geographic, temporal and
>    category similarity.
> 7. Number of removals is configurable.
> 8. Live replanning can restrict destruction to an affected chunk.
> 9. Removed visits are returned to the caller so repair.py can
>    restore/reinsert them.
> 10. Destroy does NOT decide whether the resulting solution is
>     better. The ALNS objective handles that after repair.

### [`DestroyConfig`](../backend/app/scheduling/phase2/destroy.py#L23) — `backend/app/scheduling/phase2/destroy.py:23`

> Configuration for ALNS destroy operators.

- Number of POIs to remove when no explicit value is given.  
  ↳ `removal_count: int = 2`
- Fractional removal can be used when the route is large. Example: 0.20 = remove approximately 20%.  
  ↳ `removal_fraction: float = 0.20`
- Maximum number of POIs that a destroy operation can remove.  
  ↳ `max_removals: Optional[int] = None`
- Do not remove mandatory POIs by default.  
  ↳ `allow_mandatory_removal: bool = False`
- Do not remove locked visits by default.  
  ↳ `allow_locked_removal: bool = False`
- Completed visits should normally remain fixed.  
  ↳ `allow_completed_removal: bool = False`
- Related-removal weights.  
  ↳ `geographic_weight: float = 0.50`
- Worst-removal weights.  
  ↳ `preference_weight: float = 0.35`
- Preference score is only one component. A high preference POI can still be removed if its contribution to the current route is poor.  
  ↳ `preference_weight: float = 0.35`
- Random seed can be supplied for reproducible testing.  
  ↳ `random_seed: Optional[int] = None`

### [`DestroyResult`](../backend/app/scheduling/phase2/destroy.py#L49) — `backend/app/scheduling/phase2/destroy.py:49`

> Result returned by a destroy operator.
>
> The original Visit objects are preserved so repair.py can
> reinsert them later.

### [`_poi_is_mandatory`](../backend/app/scheduling/phase2/destroy.py#L64) — `backend/app/scheduling/phase2/destroy.py:64`

> Determine whether a visit is protected as mandatory.

### [`_visit_is_protected`](../backend/app/scheduling/phase2/destroy.py#L77) — `backend/app/scheduling/phase2/destroy.py:77`

> Apply the hard protection rules.
>
> A protected visit must never be selected by a destroy
> operator unless the corresponding configuration explicitly
> allows it.

### [`get_removable_visits`](../backend/app/scheduling/phase2/destroy.py#L111) — `backend/app/scheduling/phase2/destroy.py:111`

> Return only visits that are legally removable.
>
> This is the central safety filter used by every destroy
> operator.

### [`_calculate_removal_count`](../backend/app/scheduling/phase2/destroy.py#L130) — `backend/app/scheduling/phase2/destroy.py:130`

> Calculate how many visits should be removed.

### [`_route_without_visits`](../backend/app/scheduling/phase2/destroy.py#L167) — `backend/app/scheduling/phase2/destroy.py:167`

> Create a shallow route copy without the selected visits.
>
> The Visit objects themselves are preserved so repair.py can
> reuse them.

### [`random_removal`](../backend/app/scheduling/phase2/destroy.py#L190) — `backend/app/scheduling/phase2/destroy.py:190`

> Randomly remove removable POIs.
>
> Purpose:
>     Exploration.
>
> Random removal intentionally does not use the LLM
> preference score to decide which POI is removed.
>
> This allows ALNS to occasionally explore solutions that
> would not be reached by a purely greedy strategy.

### [`_normalise`](../backend/app/scheduling/phase2/destroy.py#L254) — `backend/app/scheduling/phase2/destroy.py:254`

> Min-max normalisation.

### [`_estimate_visit_contribution`](../backend/app/scheduling/phase2/destroy.py#L268) — `backend/app/scheduling/phase2/destroy.py:268`

> Estimate how useful a visit currently is.
>
> This is intentionally independent from the final ALNS
> objective. It provides a destroy heuristic.
>
> Higher value means the visit is more valuable/useful.

- A POI with high preference and low travel burden is generally contributing positively to the current route.  
  ↳ `return (`
- The exact final trade-off remains the responsibility of scoring.py / ALNS.  
  ↳ `return (`

### [`_worst_removal_score`](../backend/app/scheduling/phase2/destroy.py#L299) — `backend/app/scheduling/phase2/destroy.py:299`

> Calculate a heuristic 'badness' score.
>
> Higher score means the visit is a stronger candidate for
> removal.
>
> Importantly, this does NOT simply use:
>
>     1 - LLM score
>
> Instead it considers preference, travel burden, time
> burden and cost.

- Higher preference = less likely to be removed.  
  ↳ `return (`
- Therefore use (1 - preference_norm).  
  ↳ `return (`

### [`worst_removal`](../backend/app/scheduling/phase2/destroy.py#L395) — `backend/app/scheduling/phase2/destroy.py:395`

> Remove visits with the weakest current contribution.
>
> The LLM preference score participates in this calculation,
> but it is NOT the only factor.
>
> A highly preferred POI can still become a destroy candidate
> when it causes a significant travel/time/cost burden.

- Highest badness first.  
  ↳ `scored.sort(`

### [`_category_similarity`](../backend/app/scheduling/phase2/destroy.py#L475) — `backend/app/scheduling/phase2/destroy.py:475`

> Calculate category similarity between two POIs.

### [`_geographic_similarity`](../backend/app/scheduling/phase2/destroy.py#L508) — `backend/app/scheduling/phase2/destroy.py:508`

> Approximate geographic similarity using latitude and
> longitude.
>
> This is a relative heuristic. Real road-network distance
> should be supplied by travel.py when available.

- Smooth decay.  
  ↳ `return 1.0 / (1.0 + distance * 100.0)`

### [`_temporal_similarity`](../backend/app/scheduling/phase2/destroy.py#L533) — `backend/app/scheduling/phase2/destroy.py:533`

> Estimate temporal closeness between two visits.

- Similarity decreases as the time gap increases.  
  ↳ `return 1.0 / (`

### [`_relatedness`](../backend/app/scheduling/phase2/destroy.py#L552) — `backend/app/scheduling/phase2/destroy.py:552`

> Calculate how related two visits are.
>
> Higher value = more related.

### [`related_removal`](../backend/app/scheduling/phase2/destroy.py#L582) — `backend/app/scheduling/phase2/destroy.py:582`

> Remove a group of related POIs.
>
> The first POI is selected randomly from removable visits.
>
> Additional POIs are selected according to their
> geographic, temporal and category relatedness to the seed.
>
> This allows repair.py to rebuild an entire local region of
> the itinerary rather than changing isolated POIs.

- Select a seed.  
  ↳ `seed = rng.choice(removable)`
- Select visits most related to the current destroyed group.  
  ↳ `while (`

### [`get_affected_visits`](../backend/app/scheduling/phase2/destroy.py#L680) — `backend/app/scheduling/phase2/destroy.py:680`

> Return removable visits belonging to the disruption's
> affected region.
>
> This is used for live/local replanning.
>
> Example:
>
>     Route:
>         BEACH -> MUSEUM -> FORT -> GALLERY -> PARK
>
>     Disruption:
>         affected_poi_ids = ["FORT"]
>
> The caller can use this function to restrict a destroy
> operator to the affected chunk instead of destroying the
> entire route.

- Determine a local chunk around the affected POIs.  
  ↳ `first = max(`
- We include the affected visits and their neighbouring visits. Locked/completed/mandatory visits are filtered afterwards.  
  ↳ `first = max(`

### [`destroy_affected_chunk`](../backend/app/scheduling/phase2/destroy.py#L735) — `backend/app/scheduling/phase2/destroy.py:735`

> Destroy only the locally affected part of a route.
>
> This is the main entry point for disruption-aware
> replanning.
>
> Protected visits remain untouched.

### [`apply_destroy`](../backend/app/scheduling/phase2/destroy.py#L810) — `backend/app/scheduling/phase2/destroy.py:810`

> Generic dispatcher used by ALNS.
>
> Example:
>
>     result = apply_destroy(
>         operator="related",
>         route=route,
>         request=request,
>         config=config,
>     )
>
> The ALNS controller can later choose the operator
> according to adaptive operator weights.

---

## `backend/app/scheduling/phase2/local_search.py`

### Module — [backend/app/scheduling/phase2/local_search.py](../backend/app/scheduling/phase2/local_search.py)

- Alternate descriptive name for callers that prefer an explicit verb.  
  ↳ `improve_route = local_search`

### [`LocalSearchResult.__iter__`](../backend/app/scheduling/phase2/local_search.py#L38) — `backend/app/scheduling/phase2/local_search.py:38`

- Convenient compatibility: route, score = result  
  ↳ `yield self.best_route`

### [`_candidate_orders`](../backend/app/scheduling/phase2/local_search.py#L130) — `backend/app/scheduling/phase2/local_search.py:130`

- 2-opt: reverse each contiguous subsegment  
  ↳ `else:`

### [`_evaluate_candidate`](../backend/app/scheduling/phase2/local_search.py#L178) — `backend/app/scheduling/phase2/local_search.py:178`

- Do not permit any change to a locked/completed visit's position or time.  
  ↳ `if _protected_signature(rebuilt) != _protected_signature(current_route):`
- A malformed candidate should not terminate the search.  
  ↳ `return None, None`

### [`local_search`](../backend/app/scheduling/phase2/local_search.py#L227) — `backend/app/scheduling/phase2/local_search.py:227`

> Improve a route using feasible relocate, swap, and 2-opt moves.
>
> The search uses best-improvement by default: it examines the configured
> neighbourhood and accepts the best feasible move whose score improves by
> more than ``improvement_epsilon``. It stops at a local optimum or when
> ``max_iterations`` accepted improvement rounds have been performed.
>
> Note: the current route should normally be the feasible ``best_route``
> returned by ALNS. If it is infeasible, this function returns it unchanged
> with its validation violations rather than claiming a successful result.

- Identical sequences cannot improve anything.  
  ↳ `if [v.poi.id for v in order] == [v.poi.id for v in current.visits]:`
- No strictly improving feasible neighbour was found.  
  ↳ `iterations -= 1`

---

## `backend/app/scheduling/phase2/repair.py`

### [`RepairConfig`](../backend/app/scheduling/phase2/repair.py#L31) — `backend/app/scheduling/phase2/repair.py:31`

> Configuration for ALNS repair operators.

- Main repair method.  
  ↳ `strategy: str = "greedy"`
- Maximum number of insertion attempts.  
  ↳ `max_insertions: Optional[int] = None`
- Random repair probability.  
  ↳ `random_probability: float = 0.10`
- Regret parameter.  
  ↳ `regret_k: int = 2`
- Whether an insertion must improve the current objective.  
  ↳ `require_improvement: bool = False`
- During ALNS repair we normally allow a feasible insertion even when its immediate score contribution is not positive.  
  ↳ `require_improvement: bool = False`
- ALNS itself will decide whether the resulting solution should be accepted.  
  ↳ `require_improvement: bool = False`
- Small random noise used only by random repair.  
  ↳ `random_seed: Optional[int] = None`

### [`RepairResult`](../backend/app/scheduling/phase2/repair.py#L48) — `backend/app/scheduling/phase2/repair.py:48`

> Result returned by a repair operator.

### [`_unique_candidates`](../backend/app/scheduling/phase2/repair.py#L68) — `backend/app/scheduling/phase2/repair.py:68`

> Remove duplicate POIs and POIs already present in the route.

### [`_is_protected_poi`](../backend/app/scheduling/phase2/repair.py#L88) — `backend/app/scheduling/phase2/repair.py:88`

> Determine whether a POI should be treated as protected.
>
> Destroy.py should normally already prevent protected POIs
> from entering the repair pool.
>
> This additional check prevents accidental insertion/removal
> logic from treating protected state incorrectly.

### [`_calculate_score`](../backend/app/scheduling/phase2/repair.py#L121) — `backend/app/scheduling/phase2/repair.py:121`

> Calculate the complete scheduling objective.
>
> This is deliberately centralized so repair never relies
> only on POI preference_score.

### [`_validate`](../backend/app/scheduling/phase2/repair.py#L133) — `backend/app/scheduling/phase2/repair.py:133`

> Validate the repaired route against hard constraints.

### [`_try_insert`](../backend/app/scheduling/phase2/repair.py#L147) — `backend/app/scheduling/phase2/repair.py:147`

> Try inserting one POI using the existing Phase 1 insertion
> engine.
>
> Returns:
>
>     candidate_route
>     objective_score
>     insertion_position
>
> If no feasible insertion exists:
>
>     (None, -inf, -1)

- Recalculate the complete objective explicitly.  
  ↳ `objective = _calculate_score(`
- This protects repair from depending on a partial insertion score returned by the lower-level insertion routine.  
  ↳ `objective = _calculate_score(`

### [`greedy_repair`](../backend/app/scheduling/phase2/repair.py#L180) — `backend/app/scheduling/phase2/repair.py:180`

> Greedy repair.
>
> At every iteration:
>
>     1. Examine every remaining POI.
>     2. Try every feasible insertion position.
>     3. Calculate the resulting complete objective.
>     4. Select the best candidate.
>     5. Insert it.
>     6. Repeat.
>
> This is NOT simple append-based insertion.

- Never let an optional insertion limit prevent repair from attempting all currently supplied mandatory POIs.  
  ↳ `max_insertions = max(`
- Mandatory candidates are always considered first. Once all feasible mandatory candidates have been inserted, optional POIs can compete on the objective.  
  ↳ `missing_mandatory = _missing_mandatory_candidates(`
- Evaluate every candidate in the active pool.  
  ↳ `for poi in evaluation_pool:`

### [`_get_insertion_options`](../backend/app/scheduling/phase2/repair.py#L310) — `backend/app/scheduling/phase2/repair.py:310`

> Evaluate every candidate.
>
> Each candidate receives its best feasible insertion.
>
> The current insertion.py already evaluates all positions,
> so this helper obtains the best resulting route for each POI.
>
> The list is structured so regret operators can be extended
> later without changing the public repair API.

### [`_regret_value`](../backend/app/scheduling/phase2/repair.py#L350) — `backend/app/scheduling/phase2/repair.py:350`

> Calculate regret from the available insertion scores.
>
> For maximization:
>
>     regret =
>         best_score - second_best_score
>
> for k=2.
>
> For k=3:
>
>     regret =
>         (best - second_best)
>         +
>         (best - third_best)
>
> If fewer than k options exist, the missing options are
> treated as highly undesirable.

- A POI with only one feasible location is strategically important.  
  ↳ `regret += 1_000_000.0`
- Give it a very large regret so that it is inserted before flexible candidates.  
  ↳ `regret += 1_000_000.0`

### [`regret_repair`](../backend/app/scheduling/phase2/repair.py#L381) — `backend/app/scheduling/phase2/repair.py:381`

> Regret-k repair.
>
> The candidate with the largest regret is inserted first.
>
> This helps prevent the greedy algorithm from consuming a
> candidate's only good insertion position while inserting
> another flexible candidate.
>
> Supported:
>
>     k = 2
>     k = 3
>
> The implementation also supports larger k values.

- Build candidate insertion information.  
  ↳ `evaluations: list[`
- We evaluate every remaining candidate against the current route.  
  ↳ `evaluations: list[`
- We currently have the best insertion for this candidate.  
  ↳ `evaluations.append(`
- Keep the score as the primary objective.  
  ↳ `evaluations.append(`
- Calculate regret.  
  ↳ `ranked: list[`
- Current insertion.py exposes the best insertion position for each candidate. Therefore the exact multi-position regret is not available here yet.  
  ↳ `ranked: list[`
- We still use a safe candidate-priority calculation. A future enhancement can expose all insertion positions directly from insertion.py.  
  ↳ `ranked: list[`
- Count how constrained the candidate is.  
  ↳ `route_ids = set(`
- A candidate having a much higher score than alternatives should be considered early.  
  ↳ `feasible_alternatives += 1`
- This acts as a safe approximation until insertion.py exposes every insertion position.  
  ↳ `feasible_alternatives += 1`

### [`random_repair`](../backend/app/scheduling/phase2/repair.py#L597) — `backend/app/scheduling/phase2/repair.py:597`

> Randomized repair.
>
> Randomly selects among feasible POIs while still using
> the normal insertion engine.
>
> This does NOT bypass constraints.
>
> Its purpose is diversification of the ALNS search.

- Find all feasible insertions first.  
  ↳ `for poi in remaining:`
- Randomly select one feasible candidate.  
  ↳ `selected_poi, selected_route, _score = (`

### [`apply_repair`](../backend/app/scheduling/phase2/repair.py#L712) — `backend/app/scheduling/phase2/repair.py:712`

> Apply one repair operator.
>
> Supported names:
>
>     greedy
>     regret-2
>     regret-3
>     random

### [`greedy_insert`](../backend/app/scheduling/phase2/repair.py#L795) — `backend/app/scheduling/phase2/repair.py:795`

> Convenience wrapper for greedy repair.

### [`regret_2_insert`](../backend/app/scheduling/phase2/repair.py#L813) — `backend/app/scheduling/phase2/repair.py:813`

> Convenience wrapper for regret-2 repair.

### [`regret_3_insert`](../backend/app/scheduling/phase2/repair.py#L832) — `backend/app/scheduling/phase2/repair.py:832`

> Convenience wrapper for regret-3 repair.

---

## `backend/app/scheduling/scheduler.py`

### Module — [backend/app/scheduling/scheduler.py](../backend/app/scheduling/scheduler.py)

- Optional observer: called with a stage name, returns a context manager that may yield a dict for a short output summary. The scheduler never depends on the observability layer.  
  ↳ `StageHook = Callable[[str], ContextManager[Optional[dict]]]`

### [`schedule_trip`](../backend/app/scheduling/scheduler.py#L72) — `backend/app/scheduling/scheduler.py:72`

> Generate an optimized, feasible multi-day travel itinerary.
>
> Pipeline:
>     1. Travel Matrix Preparation:
>        Ensure pairwise travel times/distances exist for all POIs.
>     2. Phase 1 (Initial Route Construction):
>        Distribute mandatory and high-priority POIs across trip days
>        using score-based greedy insertion.
>     3. Phase 2 (ALNS Optimization):
>        Apply Adaptive Large Neighborhood Search (destroy & repair)
>        to escape local minima and improve the global objective.
>     4. Phase 3 (Local Search Refinement):
>        Perform relocate, swap, and 2-opt neighborhood exploration
>        for fine-tuning visit order without violating constraints.
>     5. Itinerary Validation & Scoring:
>        Verify hard constraints and calculate final scores.

- 1. Travel Matrix  
  ↳ `if travel_matrix is None:`
- 2. Phase 1: Initial Solution  
  ↳ `with _stage(stage_hook, "schedule.phase1") as info:`
- 3. Phase 2: ALNS Optimization per Day Unscheduled places are offered only to the day whose stops are nearest (and within MAX_DETOUR_MINUTES), so day 1 cannot absorb every leftover and the Phase 1 clusters hold.  
  ↳ `scheduled = {v.poi.id for r in itinerary.daily_routes.values() for v in r.visits}`
- Available candidate pool for this day (all POIs not scheduled on other days)  
  ↳ `other_days_poi_ids = {`
- 4. Phase 3: Local Search Refinement per Day  
  ↳ `with _stage(stage_hook, "schedule.local_search") as info:`
- 5. Itinerary Totals & Validation  
  ↳ `itinerary.total_cost = sum(r.total_cost for r in itinerary.daily_routes.values())`

### [`replan_trip`](../backend/app/scheduling/scheduler.py#L224) — `backend/app/scheduling/scheduler.py:224`

> Intelligently replan an itinerary when a real-world disruption occurs.
>
> Disruption examples:
>     - Weather change: sudden rain requiring outdoor-to-indoor swaps.
>     - Unforeseen closure or traffic delay.
>     - User changes mind or group size / budget changes mid-trip.
>
> Behavior:
>     - Completed visits and locked visits remain strictly protected.
>     - Only the affected chunk or remaining unvisited portions are destroyed.
>     - Rebuilt using ALNS / repair with updated weather and time bounds.

- Repair against the replanned day's own date, not the trip start.
  ↳ `day_req = replace(`
- (v1) A new weather condition goes into a copy of the request; the caller's `TripRequest` is no longer
  mutated (KNOWN_ISSUES #21). `Disruption.delay_minutes` takes the `shift_for_delay` path instead of ALNS.
- Use ALNS on the destroyed route for targeted repair  
  ↳ `alns_res = run_alns(`

---

## `backend/app/scheduling/scoring.py`

### [`ScoringWeights`](../backend/app/scheduling/scoring.py#L12) — `backend/app/scheduling/scoring.py:12`

> Configurable objective weights.
>
> These are deliberately configurable rather than fixed
> project-wide values. The final weights can be tuned after
> testing and validation.

### [`ScoringConfig`](../backend/app/scheduling/scoring.py#L26) — `backend/app/scheduling/scoring.py:26`

> Additional parameters used for normalizing scores.
>
> Normalization prevents one metric such as distance or
> money from dominating simply because it has larger numbers.

### [`calculate_total_travel_time`](../backend/app/scheduling/scoring.py#L41) — `backend/app/scheduling/scoring.py:41`

> Total travel time for the route in minutes.

### [`calculate_total_travel_distance`](../backend/app/scheduling/scoring.py#L48) — `backend/app/scheduling/scoring.py:48`

> Total travel distance for the route in kilometres.

### [`calculate_total_waiting_time`](../backend/app/scheduling/scoring.py#L55) — `backend/app/scheduling/scoring.py:55`

> Total waiting time caused by arriving before a POI opens.

### [`calculate_total_cost`](../backend/app/scheduling/scoring.py#L62) — `backend/app/scheduling/scoring.py:62`

> Total POI entry/visit cost.
>
> Travel/fuel cost can be added later if the project model
> includes it.

### [`get_poi_preference_score`](../backend/app/scheduling/scoring.py#L77) — `backend/app/scheduling/scoring.py:77`

> Read the preference score associated with a POI.
>
> The score is expected to come from upstream preference
> processing, such as the LLM/user-preference module.
>
> If no preference score is available, use 0.

### [`calculate_preference_score`](../backend/app/scheduling/scoring.py#L90) — `backend/app/scheduling/scoring.py:90`

> Sum preference values of scheduled POIs.

### [`calculate_stability_score`](../backend/app/scheduling/scoring.py#L99) — `backend/app/scheduling/scoring.py:99`

> Measure how much of the previous route remains unchanged.
>
> This is particularly useful during Phase 2 replanning.
>
> A value of 1 means the scheduled POI sequence is identical.
>
> A value of 0 means none of the previous POIs remain in the
> same relative position.
>
> If there is no previous route, stability is neutral.

### [`normalize`](../backend/app/scheduling/scoring.py#L141) — `backend/app/scheduling/scoring.py:141`

> Convert a raw metric to a roughly comparable scale.
>
> Values are not clipped because retaining magnitude can be
> useful during optimization.

### [`calculate_visit_reward`](../backend/app/scheduling/scoring.py#L155) — `backend/app/scheduling/scoring.py:155`

> Reward for successfully scheduling useful POIs.
>
> Every feasible visit contributes one unit.
> Preference is handled separately.

### [`calculate_route_score`](../backend/app/scheduling/scoring.py#L165) — `backend/app/scheduling/scoring.py:165`

> Calculate the optimization objective for a route.
>
> Higher score = better route.
>
> Positive components:
>     - preference satisfaction
>     - number of useful visits
>     - route stability
>
> Negative components:
>     - travel time
>     - travel distance
>     - waiting time
>     - monetary cost
>
> IMPORTANT:
>     This function assumes that the route has already passed
>     the hard feasibility checks in constraints.py.

### [`compare_routes`](../backend/app/scheduling/scoring.py#L236) — `backend/app/scheduling/scoring.py:236`

> Calculate how much better/worse the candidate is.
>
> Positive value:
>     candidate is better.
>
> Negative value:
>     candidate is worse.
>
> Zero:
>     equal score.

### [`calculate_insertion_score`](../backend/app/scheduling/scoring.py#L262) — `backend/app/scheduling/scoring.py:262`

> Calculate the improvement caused by inserting a POI.
>
> This is useful for Phase 1 insertion.
>
>     positive → insertion improves route
>     negative → insertion makes route worse

---

## `backend/app/scheduling/travel.py`

### [`haversine_distance`](../backend/app/scheduling/travel.py#L14) — `backend/app/scheduling/travel.py:14`

> Calculate straight-line distance between two geographic
> coordinates using the Haversine formula.
>
> Returns:
>     Distance in kilometres.

### [`estimate_travel_time`](../backend/app/scheduling/travel.py#L54) — `backend/app/scheduling/travel.py:54`

> Estimate travel time from distance.
>
> This is only an MVP approximation.
>
> Later, this function can be replaced by a routing service
> that provides actual road-network travel times.

### [`calculate_travel_info`](../backend/app/scheduling/travel.py#L75) — `backend/app/scheduling/travel.py:75`

> Calculate travel information between two POIs.

### [`build_travel_matrix`](../backend/app/scheduling/travel.py#L119) — `backend/app/scheduling/travel.py:119`

> Build travel information between every pair of POIs.
>
> Example:
>
>     A -> B
>     A -> C
>     B -> A
>     B -> C
>     C -> A
>     C -> B
>
> The scheduler can then quickly ask:
>
>     matrix[("A", "B")]
>
> instead of recalculating the distance every time.

### [`get_travel_info`](../backend/app/scheduling/travel.py#L144) — `backend/app/scheduling/travel.py:144`

> Safely retrieve travel information from the matrix.

### [`start_leg`](../backend/app/scheduling/travel.py#L159) — `backend/app/scheduling/travel.py:159`

> (minutes, km) from the day's start location to the first stop.
>
> Used only when request.start_location_id is set AND the matrix has
> that leg (the backend adds the start point to the matrix); otherwise
> the first stop starts at daily_start_time with no travel, as before.

---

## `backend/app/schemas/__init__.py`

### [`PlanRequest`](../backend/app/schemas/__init__.py#L19) — `backend/app/schemas/__init__.py:19`

- Each day's origin; default START_LAT/START_LON (Munnar town centre).  
  ↳ `start: Optional[StartIn] = None`
- Daily lunch break (LUNCH_START / LUNCH_MINUTES); false = no break.  
  ↳ `include_lunch: bool = True`

### [`VisitOut`](../backend/app/schemas/__init__.py#L26) — `backend/app/schemas/__init__.py:26`

- from the previous stop (the day start point for the first visit)  
  ↳ `travel_minutes: int`
- false: entry_cost is the 0 default, not a known price  
  ↳ `entry_cost_known: bool`

### [`DayTotals`](../backend/app/schemas/__init__.py#L50) — `backend/app/schemas/__init__.py:50`

- Sum of known entry costs only (visits with entry_cost_known=false count as 0).  
  ↳ `cost: float`
- Visits whose entry cost is not known.  
  ↳ `unknown_cost_visits: int = 0`

### [`RouteOut`](../backend/app/schemas/__init__.py#L64) — `backend/app/schemas/__init__.py:64`

- GeoJSON LineString, [lon, lat] pairs  
  ↳ `geometry: dict`
- osrm | cache | haversine | haversine_fallback | straight_line  
  ↳ `source: str`

### [`DayOut`](../backend/app/schemas/__init__.py#L76) — `backend/app/schemas/__init__.py:76`

- Fixed breaks; no visit or travel overlaps them.  
  ↳ `breaks: list[BreakOut] = Field(default_factory=list)`

### [`RoutingOut`](../backend/app/schemas/__init__.py#L91) — `backend/app/schemas/__init__.py:91`

- osrm | cache | haversine | haversine_fallback  
  ↳ `source: str`

### [`PlanResponse`](../backend/app/schemas/__init__.py#L120) — `backend/app/schemas/__init__.py:120`

- true when the live ranking came from RECOMMENDER_CACHE (validator still applied)  
  ↳ `cache_hit: bool`

---

## `backend/app/services/itinerary_store.py`

### Module — [backend/app/services/itinerary_store.py](../backend/app/services/itinerary_store.py)

> Itinerary persistence behind a small interface.
>
> The demo uses InMemoryItineraryRepository; a Postgres implementation
> can replace it later without touching the planner or the routes.

### [`StoredItinerary`](../backend/app/services/itinerary_store.py#L16) — `backend/app/services/itinerary_store.py:16`

- Every recommended POI (scheduler form); the replan candidate pool.  
  ↳ `pois: list[POI]`
- poi_id -> recommender reason, shown next to each visit.  
  ↳ `reasons: dict[str, str] = field(default_factory=dict)`
- Travel matrix used to schedule (OSRM or fallback); reused by replans.  
  ↳ `travel_matrix: dict = field(default_factory=dict)`
- {"source": osrm|cache|haversine|haversine_fallback, "warning": str|None}  
  ↳ `routing: dict = field(default_factory=dict)`
- day -> routing.DayRoute (geometry + legs)  
  ↳ `day_routes: dict = field(default_factory=dict)`
- routing.Point of the day origin (id routing.START_ID)  
  ↳ `start: Optional[object] = None`
- POI ids whose entry_cost is a curated value (others are the 0 default).  
  ↳ `known_cost_ids: set = field(default_factory=set)`

---

## `backend/app/services/pipeline.py`

### Module — [backend/app/services/pipeline.py](../backend/app/services/pipeline.py)

> Adapter: recommender output + POI data -> scheduler POI list + TripRequest.
>
> See docs/API_CONTRACTS.md §3. Every coordinate, cost, duration and
> opening window comes from the POI data (or the curated overrides),
> never from the recommender; the recommender only contributes the
> score, the reason and the mandatory flag.

- Recommender category -> scheduler POIType (single source of truth).  
  ↳ `CATEGORY_TO_POI_TYPE: dict[str, POIType] = {`
- The export carries no religion tag, so churches/mosques are told apart from temples by name.  
  ↳ `_RELIGIOUS_NAME_TYPES = (`
- Weather words used by the app / recommender -> scheduler enum.  
  ↳ `WEATHER_ALIASES: dict[str, WeatherCondition] = {`

### [`poi_type_for`](../backend/app/services/pipeline.py#L110) — `backend/app/services/pipeline.py:110`

- Older data without a subcategory: guess from the name.  
  ↳ `if poi_type is POIType.TEMPLE:`

### [`reserve_recommendation`](../backend/app/services/pipeline.py#L171) — `backend/app/services/pipeline.py:171`

> Placeholder ranking for an indoor rain-reserve place the recommender did
> not return. Only the Python-owned components count (budget, and weather
> scored for rain), so it ranks below every recommended place and is used
> only when a replan has nothing better.

### [`to_scheduler_pois`](../backend/app/services/pipeline.py#L188) — `backend/app/services/pipeline.py:188`

> Join recommended places with POI data by poi_id.
>
> An id that is not in the POI data is rejected, never guessed.

### [`to_trip_request`](../backend/app/services/pipeline.py#L214) — `backend/app/services/pipeline.py:214`

> Build the scheduler TripRequest.
>
> - budget is split evenly per day, because the scheduler enforces
>   the budget per daily route; the per-day shares sum to the trip budget.
> - must_visit stays empty: mandatory POIs are flagged on the POI
>   (is_mandatory) since validate_route checks request.must_visit
>   against every single day.

---

## `backend/app/services/planner.py`

### Module — [backend/app/services/planner.py](../backend/app/services/planner.py)

> Planner: fetch POIs -> recommend -> adapt -> schedule -> validate, and replan.
>
> Each stage is wrapped in a trace span using the stage names from
> docs/MONITORING.md. All places, coordinates, times and costs in the
> output come from the POI data and the deterministic scheduler.

### [`check_itinerary`](../backend/app/services/planner.py#L132) — `backend/app/services/planner.py:132`

> Independent post-checks on the final itinerary.
>
> Raises GroundingError if any visit is not in the POI data; returns
> a list of violations for opening hours, day bounds, budget,
> duplicates and missing mandatory POIs.

### [`PlannerService.plan`](../backend/app/services/planner.py#L269) — `backend/app/services/planner.py:269`

- Spans recommend.shortlist, recommend.llm (per attempt), recommend.validate.  
  ↳ `def recommender_span(name, input):`
- A canned ranking that fails validation; live failures raise RecommenderUnavailable (a RuntimeError, HTTP 502).  
  ↳ `raise RecommendationRejected(str(e)) from e`
- Indoor reserve the recommender did not return: replan-only candidates.  
  ↳ `lookup = {p["poi_id"]: p for p in poi_data}`
- Road travel matrix over recommended + reserve POIs + the day start point.  
  ↳ `origin = Point(START_ID, *(start or self.settings.start_location))`

### [`PlannerService.replan`](../backend/app/services/planner.py#L433) — `backend/app/services/planner.py:433`

> Replan one day after a disruption.
>
> - Visits that are completed, or that end before the disruption
>   starts, form a frozen prefix that is never changed.
> - Only affected visits after the prefix are removed; other
>   remaining visits are locked during the repair.
> - consent=False returns a proposal and stores nothing.

- The repair applies the new weather to the rest of the day (KNOWN_ISSUES #19): once the rain hits a visit, later unsuitable visits are affected too; kept, they would make every repair infeasible and could be re-timed into the rain.  
  ↳ `hit = any(_overlaps(v, window_start, window_end) for v in unsuitable)`

### [`PlannerService._repair_day`](../backend/app/services/planner.py#L585) — `backend/app/services/planner.py:585`

- Candidates: recommended POIs not used on other days or in the frozen prefix.  
  ↳ `used_elsewhere = {`
- Same matrix (OSRM or fallback) as the original plan, so replanned travel minutes stay consistent with the stored legs.  
  ↳ `travel_matrix = stored.travel_matrix or build_travel_matrix(stored.pois, travel_mode=request.travel_`
- Schedule only the remainder of the day, starting when the prefix ends.  
  ↳ `suffix_start = prefix[-1].departure_time.time() if prefix else request.daily_start_time`
- The remainder departs from the last frozen stop (or the day start point).  
  ↳ `start_location_id=prefix[-1].poi.id if prefix else request.start_location_id,`
- Keep unaffected remaining visits; only affected ones may go.  
  ↳ `visit.locked = visit.poi.id not in affected_ids`

### [`PlannerService._retime_after_prefix`](../backend/app/services/planner.py#L670) — `backend/app/services/planner.py:670`

> Re-time the remainder so it starts after travel from the last
> frozen visit. Frozen visits keep their exact times. Visits that
> no longer fit are dropped from the end, with a warning.

- Same lunch rule as the scheduler: do not drive through the break.  
  ↳ `start = after_lunch(`
- With a prefix the leg is already in `start`; without one, rebuild adds the start leg.  
  ↳ `start_location_id=None if prefix else request.start_location_id,`
- rebuild_route started the clock after this leg; record it on the visit.  
  ↳ `first = rebuilt.visits[0]`

---

## `backend/app/services/poi_repository.py`

### Module — [backend/app/services/poi_repository.py](../backend/app/services/poi_repository.py)

> Load region POIs (fetch-engine export format) and apply curated overrides.
>
> POI file:       data/<region>_pois.json   (or POI_DATA_FILE)
> Overrides file: data/overrides/<region>.json (optional)
>
> Overrides patch facts the fetch engine cannot source (opening windows,
> closed weekdays, entry cost, visit duration, indoor/outdoor). They are
> matched by poi_id or by normalised name, because fetch-engine ids are
> positional and can change between runs.

- Keys of the fetch engine -> recommender contract (API_CONTRACTS §1).  
  ↳ `CONTRACT_FIELDS = tuple(RecommenderPOI.model_fields)`
- Optional export keys kept next to the contract fields (never sent to the LLM): subcategory feeds the adapter's POIType, wikidata_id the shortlist's popularity signal.  
  ↳ `_EXTRA_FIELDS = ("subcategory", "wikidata_id")`
- Override keys that replace a contract field.  
  ↳ `_FIELD_OVERRIDES = ("entry_cost", "visit_duration_minutes", "indoor", "outdoor")`

### [`apply_overrides`](../backend/app/services/poi_repository.py#L119) — `backend/app/services/poi_repository.py:119`

> Return copies of the POIs with override facts merged in.
>
> Adds optional keys: opening_windows, closed_weekdays, override_source,
> and entry_cost_known (true only when an override sets entry_cost; the
> fetch engine's 0 is a default, not a price).

### [`load_region_pois`](../backend/app/services/poi_repository.py#L154) — `backend/app/services/poi_repository.py:154`

> Load, validate and patch the POIs for a region.
>
> Raises POIDataError with a clear message if the file is missing.

---

## `backend/app/services/routing.py`

### Module — [backend/app/services/routing.py](../backend/app/services/routing.py)

> Road travel times and day geometry from OSRM, with a disk cache.
>
>     ROUTING_MODE=osrm       (default) OSRM /table for the matrix, /route for geometry
>     ROUTING_MODE=haversine  straight-line distance x HAVERSINE_ROAD_FACTOR, no network
>
> Every OSRM response is cached under .route_cache/ (git-ignored), keyed by a
> hash of the request (coordinates + options). Cached /table responses are
> also indexed pair by pair, so a matrix for any subset of warmed POIs is
> built without the network:
>
>     python -m backend.app.services.routing --warm munnar
>
> Failure policy: ROUTING_TIMEOUT_S per request, ROUTING_RETRIES retries,
> then the WHOLE matrix falls back to Haversine x HAVERSINE_ROAD_FACTOR and
> the result says so (source="haversine_fallback" + a warning). Never silent.
>
> Leg minutes/km reported per day are read from the same matrix the
> scheduler used, so visit.travel_minutes always equals the leg minutes;
> /route only adds the drawn geometry.

- OSRM's public server accepts at most 100 coordinates per /table request.  
  ↳ `OSRM_MAX_COORDS = int(os.getenv("OSRM_MAX_COORDS", "100"))`
- Seconds between requests while warming (the public server is rate-limited).  
  ↳ `OSRM_WARM_SLEEP_S = float(os.getenv("OSRM_WARM_SLEEP_S", "1.5"))`
- Straight line -> road distance in hilly Munnar (KNOWN_ISSUES #8).  
  ↳ `HAVERSINE_ROAD_FACTOR = float(os.getenv("HAVERSINE_ROAD_FACTOR", "1.4"))`
- Douglas-Peucker tolerance for the day geometry (metres); 0 keeps every OSRM point.  
  ↳ `ROUTE_SIMPLIFY_M = float(os.getenv("ROUTE_SIMPLIFY_M", "10"))`
- Pseudo-POI id of the day's start point in the travel matrix.  
  ↳ `START_ID = "__start__"`

### [`MatrixResult`](../backend/app/services/routing.py#L55) — `backend/app/services/routing.py:55`

- osrm | cache | haversine | haversine_fallback  
  ↳ `source: str`

### [`DayRoute`](../backend/app/services/routing.py#L63) — `backend/app/services/routing.py:63`

- osrm | cache | straight_line (no geometry from OSRM) | haversine*  
  ↳ `source: str`

### [`Router`](../backend/app/services/routing.py#L71) — `backend/app/services/routing.py:71`

- None = ROUTE_CACHE_DIR (read at use time so tests can redirect it).  
  ↳ `cache_dir: Optional[Path] = None`
- None = requests.get (looked up at call time so tests can block it).  
  ↳ `http_get: Optional[Callable] = None`

### [`Router._get`](../backend/app/services/routing.py#L97) — `backend/app/services/routing.py:97`

- re-index on next use  
  ↳ `self._pairs = None`

### [`Router.matrix`](../backend/app/services/routing.py#L156) — `backend/app/services/routing.py:156`

- KeyError: OSRM could not route some pair (null duration).  
  ↳ `warning = f"Road routing unavailable ({e}); travel times are straight-line x{self.road_factor}."`

---

## `backend/app/services/weather.py`

### Module — [backend/app/services/weather.py](../backend/app/services/weather.py)

> Weather service: Open-Meteo forecast (no key) or a mock, behind one interface.
>
> WEATHER_MODE=live  -> OpenMeteoProvider (network)
> WEATHER_MODE=mock  -> MockWeatherProvider (MOCK_WEATHER=clear|cloudy|rain|...)
>
> Forecasts are mapped to the scheduler's WeatherCondition. The worst
> condition inside a time window decides (storm > heavy_rain > rain > hot >
> cloudy > clear).

- Higher = worse; used to pick the decisive condition in a window.  
  ↳ `SEVERITY = {`

---

## `fetch_engine/config.py`

### Module — [fetch_engine/config.py](../fetch_engine/config.py)

> Configuration for the fetch engine.
>
> Secrets are read from environment variables (optionally loaded from a local
> ``.env`` file) and are never stored in source. Missing *required* values raise
> ``ConfigError`` at the point they are needed rather than failing silently.

- python-dotenv is optional at import time  
  ↳ `try:`
- Orbis 10-category taxonomy (fixed; the LLM may only choose from these).  
  ↳ `TAXONOMY = (`
- Approximate boxes - adjust to taste. Munnar is the demo region.  
  ↳ `REGIONS = {`
- Tunables for conflation (match the design doc).  
  ↳ `DEDUP_RADIUS_M = 50.0`
- Tier 3: identical names this far apart are one place when one side is a Wikidata entity (peaks, dams and parks are mapped as points far from each other).  
  ↳ `DEDUP_SAME_NAME_RADIUS_M = 2000.0`
- Public Overpass servers, tried in order. Override with OVERPASS_URLS (comma separated). overpass-api.de round-robins between lz4 and z; when one is at capacity the shared name keeps failing, so both backends are listed directly (2026-10-21: lz4 answered in 30 s while z and the shared name returned 502 "request queue is full").  
  ↳ `OVERPASS_URLS = [`
- A mirror that will not even accept a connection is skipped quickly.  
  ↳ `HTTP_CONNECT_TIMEOUT_S = 15`
- Overpass and Wikidata both require an identifying User-Agent.  
  ↳ `USER_AGENT = os.getenv(`

---

## `fetch_engine/db.py`

### Module — [fetch_engine/db.py](../fetch_engine/db.py)

> PostgreSQL/PostGIS sink (Supabase). Requires ``DATABASE_URL``.
>
> Apply ``fetch_engine/schema.sql`` once, then ``upsert_pois`` is idempotent.

### [`_connect`](../fetch_engine/db.py#L12) — `fetch_engine/db.py:12`

- imported lazily so JSON-only runs need no driver  
  ↳ `import psycopg`

---

## `fetch_engine/dedup.py`

### Module — [fetch_engine/dedup.py](../fetch_engine/dedup.py)

> Two-tier POI conflation (in-memory).
>
> Tier 1: exact identifier match (osm_id / wikidata_id / google_place_id).
> Tier 2: within ``DEDUP_RADIUS_M`` metres AND trigram name similarity >=
> ``DEDUP_NAME_SIMILARITY`` (same measure as PostgreSQL ``pg_trgm.similarity``).
> Tier 3: identical normalised name AND (either is a national park, OR within
> ``DEDUP_SAME_NAME_RADIUS_M`` with a Wikidata id on at least one side). The
> Wikidata condition keeps generic names ("Photo Point") from collapsing.

### [`deduplicate`](../fetch_engine/dedup.py#L88) — `fetch_engine/dedup.py:88`

- ~110 m, so a 3x3 neighbourhood covers the 50 m radius  
  ↳ `cell = 0.001`
- Tier 1  
  ↳ `for key in id_keys(raw):`
- Tier 2  
  ↳ `if target is None:`
- Tier 3  
  ↳ `if target is None:`

---

## `fetch_engine/enrichment/llm_categorize.py`

### Module — [fetch_engine/enrichment/llm_categorize.py](../fetch_engine/enrichment/llm_categorize.py)

> Categorisation into the fixed Orbis taxonomy.
>
> Rules run first (free, deterministic). Only POIs the rules cannot place are sent
> to Gemini, which must answer with a category from ``config.TAXONOMY``. Answers
> outside the taxonomy are rejected, never accepted or guessed.

- Ordered: first matching keyword wins. Matched against lower-cased hints.  
  ↳ `_RULES: list[tuple[str, str]] = [`
- worship_site sub-types. The OSM religion tag is checked first, then words in the name and hints (Wikidata labels such as "church building", "Hindu temple").  
  ↳ `WORSHIP_SUBCATEGORIES = ("church", "temple", "mosque")`
- Gemini may answer this instead of a category when a place is not somewhere a tourist would visit; such places are dropped (and logged), never guessed.  
  ↳ `SKIP = "skip"`

### [`rule_category`](../fetch_engine/enrichment/llm_categorize.py#L86) — `fetch_engine/enrichment/llm_categorize.py:86`

- A worship word in the name beats a weak tag (OSM often maps only a church's garden or grounds, e.g. "St Jude church" tagged leisure=garden).  
  ↳ `if any(pattern.search(poi.name) for pattern, _ in _WORSHIP_WORDS):`
- Wikidata labels use spaces ("national park"), OSM tags use underscores.  
  ↳ `hints = [h.lower().replace(" ", "_") for h in poi.hints]`

### [`categorize`](../fetch_engine/enrichment/llm_categorize.py#L139) — `fetch_engine/enrichment/llm_categorize.py:139`

> Assign ``poi.category``. Uncategorised POIs keep ``None``; POIs the LLM
> marks as not touristic are dropped and logged.

---

## `fetch_engine/export.py`

### Module — [fetch_engine/export.py](../fetch_engine/export.py)

> Export conflated POIs to JSON for the recommender (and a richer full dump).
>
> visit_duration_minutes / entry_cost / indoor / outdoor are DEFAULTS per
> category, not sourced facts - entry_cost is 0 (unknown). Replace with real data
> when available.

- Orbis taxonomy -> recommender category vocabulary.  
  ↳ `RECOMMENDER_CATEGORY = {`
- category -> (visit minutes, indoor)  
  ↳ `_DEFAULTS = {`

### [`to_recommender_json`](../fetch_engine/export.py#L36) — `fetch_engine/export.py:36`

- church | temple | mosque for "religious", else None. Not sent to the LLM.  
  ↳ `"subcategory": p.subcategory,`
- Popularity signal for the backend shortlist. Not sent to the LLM.  
  ↳ `"wikidata_id": p.wikidata_id,`

---

## `fetch_engine/filters.py`

### Module — [fetch_engine/filters.py](../fetch_engine/filters.py)

> Name-based filtering of conflated POIs (runs after dedup, before categorisation).
>
> OSM tags are added by volunteers and are sometimes wrong (a car park tagged
> ``leisure=park``, a lodge tagged ``tourism=attraction``). Names are a cheap
> second signal. Every dropped place is logged with its reason; nothing is
> removed silently.

- Whole words only, so "Spice Garden" is not caught by "spa".  
  ↳ `_EXCLUDE_WORDS = ("parking", "resort", "stay", "hotel", "lodge", "homestay", "spa", "shop", "store")`
- Numbered placeholders such as "Point #9" or "Spot 3".  
  ↳ `_PLACEHOLDER_RE = re.compile(r"^(point|spot|view\s*point)\s*#?\s*\d+$", re.IGNORECASE)`
- "Tea" says nothing about the place  
  ↳ `_MIN_NAME_LEN = 4`
- Schools and colleges (often tagged as worship sites when they run a chapel).  
  ↳ `_SCHOOL_RE = re.compile(`
- Kerala school acronyms, upper case only: GHSS, LFGHS, SMHSS, GLPS, AUPS.  
  ↳ `_SCHOOL_ACRONYM_RE = re.compile(r"\b[A-Z]{0,6}(HSS?|LPS|UPS)\b")`
- OSM fragments of a larger place ("Part of Mount Carmel Church").  
  ↳ `_PART_OF_RE = re.compile(r"^part of\s", re.IGNORECASE)`

---

## `fetch_engine/http.py`

### Module — [fetch_engine/http.py](../fetch_engine/http.py)

> HTTP helper: mirror rotation, retries with backoff, and an on-disk cache.
>
> The cache makes demos work offline and lets a partially failed run resume
> without re-requesting what already succeeded.

### [`request_json`](../fetch_engine/http.py#L30) — `fetch_engine/http.py:30`

> Perform a request returning JSON.
>
> - ``url`` may be a list of mirrors; each round tries every mirror in order.
> - A cached response younger than ``CACHE_TTL_S`` is used unless ``refresh``.
> - ``offline=True`` uses the cache (any age) and never touches the network.

---

## `fetch_engine/models.py`

### [`RawPOI`](../fetch_engine/models.py#L9) — `fetch_engine/models.py:9`

- "osm" | "wikidata" | "google"  
  ↳ `source: str`
- Free-text hints used for categorisation, e.g. "tourism=museum", "waterfall".  
  ↳ `hints: list[str] = field(default_factory=list)`

### [`POI`](../fetch_engine/models.py#L26) — `fetch_engine/models.py:26`

- Only for worship_site: "church" | "temple" | "mosque" (None if unknown).  
  ↳ `subcategory: Optional[str] = None`

---

## `fetch_engine/pipeline.py`

### Module — [fetch_engine/pipeline.py](../fetch_engine/pipeline.py)

> Fetch pipeline orchestration and CLI.
>
> Examples:
>     python -m fetch_engine.pipeline --region munnar --out data/munnar_pois.json
>     python -m fetch_engine.pipeline --region munnar --offline      # use cache only
>     python -m fetch_engine.pipeline --region munnar --llm --db     # Gemini + Postgres

### [`run`](../fetch_engine/pipeline.py#L19) — `fetch_engine/pipeline.py:19`

> Fetch -> conflate -> name filter -> categorise. ``raws`` lets tests inject source data.
>
> ``osm_json`` / ``wikidata_json`` load a manually exported file instead of
> calling the live service (fallback when a public server is down).

- OSM is the backbone; others degrade gracefully  
  ↳ `if name == "osm":`

---

## `fetch_engine/sources/google_source.py`

### Module — [fetch_engine/sources/google_source.py](../fetch_engine/sources/google_source.py)

> Google Places data source (optional, selective backfill).
>
> Per Google's terms only ``place_id``, name and coordinates are kept. Enabled
> only when ``GOOGLE_PLACES_API_KEY`` is set and ``--google`` is passed.

### [`fetch`](../fetch_engine/sources/google_source.py#L14) — `fetch_engine/sources/google_source.py:14`

- Radius capped by the API at 50 km.  
  ↳ `radius = min(50_000.0, 111_000 * max(region.north - region.south, region.east - region.west) / 2)`

---

## `fetch_engine/sources/osm_source.py`

### Module — [fetch_engine/sources/osm_source.py](../fetch_engine/sources/osm_source.py)

> OpenStreetMap (Overpass) data source integration.
>
> One big union query is the most common cause of Overpass 502/504 errors, so the
> live fetch sends several small queries (one per feature group). Groups that
> succeed are cached, so a re-run only retries the ones that failed.

- group name -> Overpass selector (without bbox)  
  ↳ `GROUPS: dict[str, str] = {`
- Declaring a small memory budget (default is 512 MiB) lets a busy server admit the query sooner; one group's result is a few hundred KB at most.  
  ↳ `_SETTINGS = "[out:json][timeout:90][maxsize:67108864]"`

### [`parse_elements`](../fetch_engine/sources/osm_source.py#L52) — `fetch_engine/sources/osm_source.py:52`

> Convert an Overpass JSON payload into RawPOIs.
>
> Elements without a name or coordinates are skipped and counted in the log.

### [`fetch`](../fetch_engine/sources/osm_source.py#L99) — `fetch_engine/sources/osm_source.py:99`

- servers are down; don't burn minutes retrying  
  ↳ `if ok == 0 and len(failed) >= 2:`

---

## `fetch_engine/sources/wikidata_source.py`

### Module — [fetch_engine/sources/wikidata_source.py](../fetch_engine/sources/wikidata_source.py)

- Wikidata classes of interest (instance-of / subclass-of). Verify against https://www.wikidata.org if results look odd.  
  ↳ `TYPE_QIDS = (`
- tourist attraction  
  ↳ `"Q570116",`
- monument  
  ↳ `"Q4989906",`
- waterfall  
  ↳ `"Q34038",`
- mountain  
  ↳ `"Q8502",`
- beach  
  ↳ `"Q40080",`
- national park  
  ↳ `"Q46169",`
- museum  
  ↳ `"Q33506",`
- temple  
  ↳ `"Q44539",`
- church building  
  ↳ `"Q16970",`
- mosque  
  ↳ `"Q32815",`
- fortification  
  ↳ `"Q57821",`
- lake  
  ↳ `"Q23397",`
- dam  
  ↳ `"Q12323",`

### [`parse_bindings`](../fetch_engine/sources/wikidata_source.py#L47) — `fetch_engine/sources/wikidata_source.py:47`

- unlabeled or no coordinates  
  ↳ `continue`

---

## `recommender/canned.py`

### Module — [recommender/canned.py](../recommender/canned.py)

> Deterministic offline recommender (RECOMMENDER_MODE=canned).
>
> Used when Gemini or the internet is unavailable during the demo.
> It scores only the given POIs with simple keyword / category rules
> and produces the same shape as the live path, so the validator can
> check it exactly like an LLM reply.

- Interest keyword -> recommender categories it relates to.  
  ↳ `INTEREST_CATEGORIES = {`
- Categories considered "related" for a partial category match.  
  ↳ `RELATED_CATEGORIES = {`

### [`canned_recommendations`](../recommender/canned.py#L89) — `recommender/canned.py:89`

> Build a recommendation result from the POI list alone.
>
> Returns the same dict shape as recommendation.get_recommendations,
> sorted by score (ties broken by poi_id for determinism).

---

## `recommender/main.py`

### [`recommend`](../recommender/main.py#L52) — `recommender/main.py:52`

- Gemini API request failed.  
  ↳ `raise HTTPException(`
- Invalid recommendation data or JSON.  
  ↳ `raise HTTPException(`
- Unexpected server-side error.  
  ↳ `logger.exception("Unexpected error in /recommend")`

### [`recommend_demo`](../recommender/main.py#L107) — `recommender/main.py:107`

- Return only the fields required by the scheduler.  
  ↳ `scheduler_result = {`

---

## `recommender/prompt.py`

### [`build_recommendation_prompt`](../recommender/prompt.py#L19) — `recommender/prompt.py:19`

- One compact line per POI keeps the prompt small.  
  ↳ `pois_json = "[\n" + ",\n".join(`

---

## `recommender/recommendation.py`

### Module — [recommender/recommendation.py](../recommender/recommendation.py)

- Room for ~40 recommendations with reasons.  
  ↳ `MAX_TOKENS = int(os.getenv("RECOMMENDER_MAX_TOKENS", "8000"))`
- Seconds to wait for one Gemini reply. A slower reply is treated as a failed call (with RECOMMENDER_FALLBACK=canned the plan uses the canned ranking).  
  ↳ `TIMEOUT_S = float(os.getenv("RECOMMENDER_TIMEOUT_S", "45"))`

### [`get_llm_client`](../recommender/recommendation.py#L25) — `recommender/recommendation.py:25`

> Create the Gemini client on first use.
>
> The key is checked here, not at import time, so the canned
> recommender and the tests work without a key. A live call
> without a key fails loudly.

- The service retries an invalid reply itself; SDK retries would multiply the wait on a slow or failing call.  
  ↳ `max_retries=0`

### [`call_llm`](../recommender/recommendation.py#L47) — `recommender/recommendation.py:47`

> Send the prompt to Gemini and return the raw text reply.
>
> If a stats dict is given, it receives prompt_chars, prompt_tokens
> and completion_tokens (token counts when the API reports them).

- 1. Call Gemini and handle API errors.  
  ↳ `try:`
- 2. Check whether Gemini returned usable content.  
  ↳ `if not response.choices:`

### [`parse_llm_reply`](../recommender/recommendation.py#L114) — `recommender/recommendation.py:114`

> Parse a raw LLM reply and add the Python-calculated scores.
>
> Unknown POI ids, renamed POIs and malformed replies are
> rejected with ValueError; nothing is repaired silently.

- 3. Remove optional Markdown code fences.  
  ↳ `if content.startswith("```"):`
- 4. Parse JSON safely.  
  ↳ `try:`
- 5. Check the response structure.  
  ↳ `if not isinstance(result, dict):`
- Gemini is responsible for only these four scores.  
  ↳ `llm_scores = [`
- Python calculates these two scores.  
  ↳ `python_scores = [`
- All six scores contribute to the final score.  
  ↳ `required_scores = llm_scores + python_scores`
- 6. Check each recommendation's structure.  
  ↳ `if not isinstance(recommendation, dict):`
- Check that Gemini returned all four semantic scores.  
  ↳ `missing_scores = [`
- Check the original POI name.  
  ↳ `if recommendation.get("name") != poi["name"]:`
- Calculate the mandatory flag in Python.  
  ↳ `is_mandatory = (`
- Remove irrelevant optional POIs.  
  ↳ `if breakdown["poi_relevance"] == 0 and not is_mandatory:`
- Calculate budget and weather scores in Python.  
  ↳ `breakdown["budget_match"] = calculate_budget_score(`
- Calculate the total score using all six components.  
  ↳ `recommendation["recommendation_score"] = sum(`
- 11. Sort highest-scoring POIs first.  
  ↳ `filtered_recommendations.sort(`

---

## `recommender/scoring.py`

### [`calculate_budget_score`](../recommender/scoring.py#L1) — `recommender/scoring.py:1`

> Return 1 if entry cost is within 10% of the total budget.
> Otherwise, return 0.
> Reject invalid budget and entry-cost values.

---

## `recommender/service.py`

### Module — [recommender/service.py](../recommender/service.py)

> In-process entry point for the recommender.
>
> RECOMMENDER_MODE selects the path:
>
>     live   - Gemini ranks the candidate list (needs GEMINI_API_KEY)
>     canned - deterministic offline rules (demo fallback)
>
> The validator runs on both paths.
>
> recommend(...)  ranks exactly the POIs it is given (used by the
>                 standalone FastAPI app in main.py).
> select(...)     the backend chain: deterministic shortlist -> LLM
>                 (one retry on an invalid reply) -> validator -> diversity
>                 cap -> top results. After the retry it raises RecommenderUnavailable
>                 (HTTP 502), unless RECOMMENDER_FALLBACK=canned, in which
>                 case the canned ranking is used and labelled
>                 mode="canned_fallback".

- Invalid live replies are retried this many times before failing.  
  ↳ `RECOMMENDER_RETRIES = _env_int("RECOMMENDER_RETRIES", 1)`
- Rough minutes per stop (visit + travel) used to estimate how many visits fit in a day; the LLM is asked for MIN..MAX times that many places so the scheduler can choose.  
  ↳ `RECOMMEND_SLOT_MINUTES = _env_int("RECOMMEND_SLOT_MINUTES", 75)`
- With a candidate list, a stop = the median candidate visit duration plus this travel allowance (Munnar OSRM legs are mostly 5-20 min), never below the minimum.  
  ↳ `RECOMMEND_TRAVEL_MINUTES = _env_int("RECOMMEND_TRAVEL_MINUTES", 15)`
- When the user lists two or more preferred categories, no single category may hold more than this share of the estimated visits (must-visits exempt).  
  ↳ `RECOMMEND_CATEGORY_SHARE = _env_float("RECOMMEND_CATEGORY_SHARE", 0.6)`
- RECOMMENDER_CACHE=1: reuse a live Gemini reply for the same preferences, shortlist and model (in-memory, per process). The cached reply is validated again on every hit.  
  ↳ `_CACHE: dict = {}`

### [`Selection`](../recommender/service.py#L67) — `recommender/service.py:67`

- Estimated visits for the trip (from the shortlist's visit durations).  
  ↳ `visits_needed: int`
- Places dropped by the diversity cap (lowest-scored of an over-full category).  
  ↳ `capped_ids: list`
- The live reply came from RECOMMENDER_CACHE (validated again).  
  ↳ `cache_hit: bool = False`

### [`recommend`](../recommender/service.py#L119) — `recommender/service.py:119`

> Rank the given POIs and validate the result against them.
>
> Raises RuntimeError if the LLM call fails and ValueError if the
> reply is invalid (unknown ids, bad scores, missing must-visits).

### [`slot_minutes`](../recommender/service.py#L128) — `recommender/service.py:128`

> Minutes per stop: median visit duration of the candidates + travel
> allowance; RECOMMEND_SLOT_MINUTES when no durations are known.

### [`diversify`](../recommender/service.py#L182) — `recommender/service.py:182`

> Apply the category cap: keep the best-scored places of each category up
> to the cap; must-visits always stay (and count towards it).
>
> Returns (response, dropped poi_ids). The scheduler then cannot fill a
> trip with one category when the user asked for several.
>
> The cap never drops a place that is needed to fill the trip: per
> category it is max(share x visits, visits - places of the other
> categories). Example: a 3-day heritage + religious + museum trip in
> Munnar (no historical places, 2 museums) keeps 19 worship sites, not 13,
> so day 3 is not left empty.

### [`select`](../recommender/service.py#L257) — `recommender/service.py:257`

> Shortlist, rank and validate.
>
> stage_hook(name, input) is a context manager yielding an object with
> mutable .output and .meta (the backend passes its trace span); it is
> called for recommend.shortlist, recommend.llm (once per attempt) and
> recommend.validate. Rejected attempts set meta.rejected=True.
>
> Raises ValueError if a canned result fails validation and
> RecommenderUnavailable if live mode gives no valid reply.

- The recommender only ever sees the contract fields.  
  ↳ `view = [{key: poi[key] for key in CONTRACT_FIELDS} for poi in selected.pois]`
- Malformed or ungrounded reply (bad JSON, unknown id, renamed POI).  
  ↳ `s.meta["rejected"] = True`
- Gemini unreachable or key missing: retrying the same call will not help.  
  ↳ `last_error = e`

---

## `recommender/shortlist.py`

### Module — [recommender/shortlist.py](../recommender/shortlist.py)

> Deterministic candidate shortlist (runs before the LLM).
>
> Cuts the full region list (194 places for Munnar) down to about 40-60
> candidates so the prompt stays small and the LLM ranks only plausible
> places. Nothing here invents data: every signal comes from the POI
> rows (contract fields plus the optional keys opening_windows,
> closed_weekdays, override_source, subcategory, wikidata_id).
>
> Steps, in order:
> 1. hard filters: open on at least one trip day for long enough,
>    entry cost fits the per-day budget, within SHORTLIST_MAX_DISTANCE_KM
>    of the trip centre;
> 2. one place per name (keeps the best of "Photo Point" x3 or
>    "Anamudi" / "Anamudi Peak");
> 3. score = interest/category match + weather + popularity - distance;
> 4. take must-visits, then the best places matching the user under
>    per-category caps (a higher cap for categories the user asked for, a
>    low cap for worship sites unless the user asked for them; worship
>    sites alternate church / temple / mosque); only if fewer than
>    SHORTLIST_MIN match, add at most SHORTLIST_TOPUP_MAX popular places;
> 5. always add a small reserve of indoor places so a rain replan has
>    replacements (KNOWN_ISSUES #20).
>
> Same input -> same output (ties broken by poi_id).

- Size of the shortlist sent to the LLM.  
  ↳ `SHORTLIST_MAX = _env_int("SHORTLIST_MAX", 50)`
- At most this many places of one category; categories the user asked for (preferred_categories, or worship via religious/heritage interests) get the higher cap; worship sites get the low cap otherwise.  
  ↳ `SHORTLIST_CATEGORY_CAP = _env_int("SHORTLIST_CATEGORY_CAP", 12)`
- Places that match nothing the user asked for, added only when fewer than SHORTLIST_MIN places match (popular ones first).  
  ↳ `SHORTLIST_TOPUP_MAX = _env_int("SHORTLIST_TOPUP_MAX", 5)`
- Indoor places always kept for rain replans.  
  ↳ `SHORTLIST_INDOOR_RESERVE = _env_int("SHORTLIST_INDOOR_RESERVE", 4)`
- Places further than this from the trip centre are dropped; closer ones lose one point per SHORTLIST_DISTANCE_DECAY_KM.  
  ↳ `SHORTLIST_MAX_DISTANCE_KM = _env_float("SHORTLIST_MAX_DISTANCE_KM", 40.0)`
- Two places count as the same when one normalised name starts with the other (e.g. "anamudi" / "anamudi peak") and they are this close.  
  ↳ `SHORTLIST_SAME_NAME_RADIUS_KM = _env_float("SHORTLIST_SAME_NAME_RADIUS_KM", 3.0)`
- Default opening window when a place has no override (same as the backend adapter).  
  ↳ `DEFAULT_OPENING = ("09:00", "18:00")`
- Trip centres (town centre coordinates). Unknown destinations use the median of the candidate coordinates.  
  ↳ `REGION_CENTRES = {`
- Interest words that mean the user wants worship / heritage places.  
  ↳ `RELIGIOUS_INTERESTS = {`
- Indoor reserve preference: museums first, then markets, then the rest.  
  ↳ `_RESERVE_CATEGORY_ORDER = {"museum": 0, "shopping": 1}`

### [`build_shortlist`](../recommender/shortlist.py#L172) — `recommender/shortlist.py:172`

- entry_cost is per person.  
  ↳ `group = max(1, user_preferences.get("group_size", 1))`
- One place per name: keep the best-scoring one (must-visits win).  
  ↳ `kept: list[tuple[float, str, dict, int, int]] = []`
- Places matching the user first, best score first; worship sites alternate between sub-types so one religion does not fill the cap.  
  ↳ `matching = _alternate_worship([item[2] for item in kept if item[3] > 0])`
- Only when too few places match: a few popular places so the LLM has a choice.  
  ↳ `if matched < SHORTLIST_MIN:`
- Indoor reserve for rain replans (outside the caps and the size limit).  
  ↳ `chosen = {p["poi_id"] for p in selected}`

### [`_alternate_worship`](../recommender/shortlist.py#L306) — `recommender/shortlist.py:306`

> Keep the order of non-worship places; refill the worship positions
> round-robin by subcategory (church / temple / mosque / unknown), each
> sub-type in its own score order.

---

## `recommender/validator.py`

### [`validate_recommendations`](../recommender/validator.py#L5) — `recommender/validator.py:5`

- Allowed maximum score for each component.  
  ↳ `score_limits = {`
- Support must-visit values supplied as either names or IDs.  
  ↳ `must_visit = set(user_preferences.get("must_visit", []))`
- 1. Check that the POI exists in the original input.  
  ↳ `if poi_id not in poi_lookup:`
- 2. Prevent duplicate recommendations.  
  ↳ `if poi_id in seen_ids:`
- 3. Check that the name matches the original POI.  
  ↳ `if recommendation.name != original_poi["name"]:`
- 4. Check the mandatory flag.  
  ↳ `expected_mandatory = poi_id in mandatory_ids`
- 5. Validate every individual score component.  
  ↳ `for component, maximum in score_limits.items():`
- 5A. Verify the budget score independently.  
  ↳ `if "budget" in user_preferences:`
- 5B. Verify the weather score independently.  
  ↳ `if "weather_condition" in user_preferences:`
- 5C. Reject irrelevant optional POIs.  
  ↳ `if breakdown.poi_relevance == 0 and not expected_mandatory:`
- 6. Ensure mandatory POIs receive the mandatory score.  
  ↳ `expected_must_visit_score = (`
- 7. Recalculate the total from the components.  
  ↳ `calculated_score = sum(`
- 8. Ensure every requested must-visit POI is recommended.  
  ↳ `missing_mandatory = mandatory_ids - recommended_ids`

---

## `tests/backend/conftest.py`

### [`make_preferences`](../tests/backend/conftest.py#L56) — `tests/backend/conftest.py:56`

- A Tuesday, so the Monday closure override does not apply.  
  ↳ `"start_date": "2026-11-03",`

---

## `tests/backend/test_adapter.py`

### [`test_every_recommender_category_is_mapped`](../tests/backend/test_adapter.py#L46) — `tests/backend/test_adapter.py:46`

- The fetch engine's export vocabulary is the source of recommender categories.  
  ↳ `assert set(RECOMMENDER_CATEGORY.values()) == set(CATEGORY_TO_POI_TYPE)`

### [`test_religious_subcategory_beats_name_guess`](../tests/backend/test_adapter.py#L56) — `tests/backend/test_adapter.py:56`

- "Christ Church Temple Road" would be guessed as a church; the data says temple.  
  ↳ `assert poi_type_for("religious", "Christ Church Temple Road", "temple") is POIType.TEMPLE`

### [`test_scheduler_poi_fields_come_from_data`](../tests/backend/test_adapter.py#L75) — `tests/backend/test_adapter.py:75`

- Default opening window when no override exists.  
  ↳ `assert [(w.start, w.end) for w in poi.opening_windows] == [(time(9), time(18))]`
- Outdoor-only places are not suitable in rain; indoor ones are.  
  ↳ `assert not poi.is_weather_suitable(WeatherCondition.RAIN)`

### [`test_overrides_merge_by_name`](../tests/backend/test_adapter.py#L112) — `tests/backend/test_adapter.py:112`

- The recommender only ever sees the contract fields.  
  ↳ `assert set(recommender_view(museum)) == {`

### [`test_override_entry_cost_applies`](../tests/backend/test_adapter.py#L139) — `tests/backend/test_adapter.py:139`

- input not mutated  
  ↳ `assert poi_rows[1]["entry_cost"] == 30`

### [`test_entry_cost_known_only_when_an_override_sets_it`](../tests/backend/test_adapter.py#L160) — `tests/backend/test_adapter.py:160`

- An override without entry_cost, and the fetch default 0, are not known prices.  
  ↳ `assert known["fx_003"] is False and known["fx_001"] is False`

---

## `tests/backend/test_api.py`

### [`test_plan_is_grounded_feasible_and_within_budget`](../tests/backend/test_api.py#L41) — `tests/backend/test_api.py:41`

- KeyError = invented place  
  ↳ `source = FIXTURE_POIS[visit["poi_id"]]`
- Overridden opening window (10:00-17:00) is respected.  
  ↳ `for _, visit in visits:`
- costs 6000, above the budget  
  ↳ `assert "fx_013" not in ids`
- must-visit  
  ↳ `assert "fx_001" in ids`

### [`test_plan_rejects_invented_poi_from_llm`](../tests/backend/test_api.py#L82) — `tests/backend/test_api.py:82`

- The planner reads the mode at construction; build a fresh app in live mode.  
  ↳ `from fastapi.testclient import TestClient`
- One retry, then a loud 502 (no fallback configured).  
  ↳ `assert response.status_code == 502`

---

## `tests/backend/test_lunch.py`

### [`test_after_lunch_rules`](../tests/backend/test_lunch.py#L31) — `tests/backend/test_lunch.py:31`

- all before lunch  
  ↳ `assert after_lunch(at(11), 30, 60, request) == at(11, 30)`
- drive would cross lunch: leave at 14:00  
  ↳ `assert after_lunch(at(12, 50), 20, 45, request) == at(14, 20)`
- arrive 12:40, lunch, then visit  
  ↳ `assert after_lunch(at(12, 30), 10, 45, request) == at(14)`
- inside lunch  
  ↳ `assert after_lunch(at(13, 30), 0, 30, request) == at(14)`
- after lunch  
  ↳ `assert after_lunch(at(14, 10), 15, 60, request) == at(14, 25)`

### [`test_no_visit_or_travel_overlaps_lunch`](../tests/backend/test_lunch.py#L43) — `tests/backend/test_lunch.py:43`

- day start  
  ↳ `previous_end = 9 * 60`
- The leg is driven either right after the previous stop, or right after lunch.  
  ↳ `leg = visit["travel_minutes"]`

### [`test_day_that_ends_inside_lunch_still_validates`](../tests/backend/test_lunch.py#L63) — `tests/backend/test_lunch.py:63`

- The break is clipped at the day end; everything happens before 13:00.  
  ↳ `assert day["breaks"] == [{"type": "lunch", "start": "13:00", "end": "13:30"}]`

### [`test_check_itinerary_reports_a_visit_inside_lunch`](../tests/backend/test_lunch.py#L89) — `tests/backend/test_lunch.py:89`

- Move the first visit into the lunch hour and turn the break on.  
  ↳ `shift = datetime.combine(visit.arrival_time.date(), time(13, 15)) - visit.arrival_time`

---

## `tests/backend/test_recommender_service.py`

### [`test_canned_output_passes_validator_and_is_deterministic`](../tests/backend/test_recommender_service.py#L13) — `tests/backend/test_recommender_service.py:13`

- Must-visit is present and flagged.  
  ↳ `hill = next(r for r in first.recommended_places if r.name == "Fixture Hill Viewpoint")`

### [`test_canned_skips_irrelevant_places`](../tests/backend/test_recommender_service.py#L26) — `tests/backend/test_recommender_service.py:26`

- Shopping / leisure / religious match none of nature, tea, photography or the preferred categories.  
  ↳ `assert "Fixture Spice Market" not in names`

---

## `tests/backend/test_replan.py`

### [`test_rain_swaps_outdoor_stops_and_keeps_completed_visit`](../tests/backend/test_replan.py#L28) — `tests/backend/test_replan.py:28`

- Completed visit: same place, same times, marked completed.  
  ↳ `assert after[0]["poi_id"] == completed["poi_id"]`
- No non-mandatory outdoor-only stop remains inside the rain window.  
  ↳ `for visit in after[1:]:`

### [`test_consent_false_is_a_proposal_and_not_stored`](../tests/backend/test_replan.py#L86) — `tests/backend/test_replan.py:86`

- Seeded ALNS: accepting gives exactly what was proposed.  
  ↳ `assert applied["itinerary"]["days"] == proposal["itinerary"]["days"]`

### [`test_replan_of_day_two_keeps_day_two_dates`](../tests/backend/test_replan.py#L126) — `tests/backend/test_replan.py:126`

- check_itinerary flags any visit dated on the wrong day.  
  ↳ `assert result["itinerary"]["feasible"], result["itinerary"]["violations"]`

---

## `tests/backend/test_routing.py`

### [`FakeOSRM._leg`](../tests/backend/test_routing.py#L23) — `tests/backend/test_routing.py:23`

- seconds (36 km/h), metres  
  ↳ `return km * 100.0, km * 1000.0`

### [`test_matrix_from_osrm_then_from_cache`](../tests/backend/test_routing.py#L79) — `tests/backend/test_routing.py:79`

- timeout  
  ↳ `assert fake.calls[0][1] == 10`
- Same points, and any subset of warmed points: no network.  
  ↳ `again = Router(mode="osrm", http_get=fake, cache_dir=tmp_path / "rc").matrix(POINTS[:3])`

### [`test_large_matrices_are_chunked`](../tests/backend/test_routing.py#L96) — `tests/backend/test_routing.py:96`

- 3 groups of 2 -> 3 x 3 blocks  
  ↳ `assert len(fake.calls) == 9`

### [`test_failure_retries_once_then_falls_back_loudly`](../tests/backend/test_routing.py#L108) — `tests/backend/test_routing.py:108`

- one retry  
  ↳ `assert len(fake.calls) == 2`

### [`test_day_route_legs_come_from_the_matrix`](../tests/backend/test_routing.py#L127) — `tests/backend/test_routing.py:127`

- Geometry failure: straight lines, said explicitly; legs unchanged.  
  ↳ `broken = router(tmp_path / "other", FakeOSRM(fail=5)).day_route(stops, matrix, "osrm")`

### [`test_plan_uses_osrm_matrix_start_point_and_matching_legs`](../tests/backend/test_routing.py#L154) — `tests/backend/test_routing.py:154`

- The first stop has a real leg from the start point.  
  ↳ `assert visits[0]["travel_minutes"] > 0`

### [`test_rain_replan_reuses_the_stored_osrm_matrix`](../tests/backend/test_routing.py#L181) — `tests/backend/test_routing.py:181`

- no new matrix  
  ↳ `assert sum("/table/" in u for u, _ in fake.calls) == table_calls`

### [`test_rain_replan_keeps_route_lunch_and_never_moves_outdoor_stops_into_rain`](../tests/backend/test_routing.py#L226) — `tests/backend/test_routing.py:226`

- Outdoor interests: the museums are only in the rain reserve.  
  ↳ `body = plan(client, number_of_days=1, interests=["photography"],`
- Rain over the second outdoor stop only; later outdoor stops sit after the window.  
  ↳ `window = {"start": outdoor[1]["arrival"], "end": outdoor[1]["departure"]}`
- Same plan; only route.source differs (the applied call reads the proposal's cached geometry).  
  ↳ `assert [d["visits"] for d in responses[0]["itinerary"]["days"]] == [d["visits"] for d in responses[1`
- No outdoor stop after the rain starts (the repair applies rain to the rest of the day).  
  ↳ `rain_start = _minutes("00:00", window["start"])`

### [`test_simplify_keeps_ends_and_shape`](../tests/backend/test_routing.py#L267) — `tests/backend/test_routing.py:267`

- A straight road with 100 points collapses to its ends; a right-angle bend keeps the corner.  
  ↳ `straight = [[77.0 + i * 0.0001, 10.0] for i in range(100)]`

---

## `tests/backend/test_selection_api.py`

### [`test_plan_reports_shortlist_and_grounded_rain_reserve`](../tests/backend/test_selection_api.py#L29) — `tests/backend/test_selection_api.py:29`

- Grounding: every recommended and scheduled place is in the data, unchanged.  
  ↳ `for rec in body["recommended"]:`

### [`test_rain_replan_can_use_a_reserve_place_the_recommender_skipped`](../tests/backend/test_selection_api.py#L54) — `tests/backend/test_selection_api.py:54`

- Outdoor-only interests: canned ranking does not recommend the museums.  
  ↳ `body = plan(`
- Every recommended place is outdoor, so all replacements come from the reserve.  
  ↳ `added = [c["poi_id"] for c in result["changes"] if c["action"] == "added"]`

### [`test_repository_keeps_subcategory_for_the_adapter`](../tests/backend/test_selection_api.py#L125) — `tests/backend/test_selection_api.py:125`

- Without the kept subcategory the name guess would say church.  
  ↳ `assert poi.poi_type is POIType.TEMPLE`

### [`test_plan_reports_cache_hit_with_recommender_cache`](../tests/backend/test_selection_api.py#L136) — `tests/backend/test_selection_api.py:136`

- A second Gemini call would fail: the fake has only one reply queued.  
  ↳ `second = live_client.post("/api/plan", json={"preferences": prefs}).json()`

---

## `tests/backend/test_weather.py`

### Module — [tests/backend/test_weather.py](../tests/backend/test_weather.py)

- Shape of an Open-Meteo hourly response (recorded format, values made up).  
  ↳ `OPEN_METEO_SAMPLE = {`

---

## `tests/recommender/test_api.py`

### [`test_recommend_demo_success_with_mocked_llm`](../tests/recommender/test_api.py#L117) — `tests/recommender/test_api.py:117`

- Verify that only scheduler-required fields are returned.  
  ↳ `expected_fields = {`

---

## `tests/recommender/test_empty_recommendations.py`

### [`test_empty_recommendation_list_is_accepted`](../tests/recommender/test_empty_recommendations.py#L6) — `tests/recommender/test_empty_recommendations.py:6`

- An empty list is valid when no places are mandatory.  
  ↳ `result = {`

### [`test_missing_mandatory_poi_is_rejected`](../tests/recommender/test_empty_recommendations.py#L16) — `tests/recommender/test_empty_recommendations.py:16`

- Eravikulam National Park is mandatory.  
  ↳ `user_preferences = {`

---

## `tests/recommender/test_selection.py`

### [`test_live_sends_only_shortlisted_contract_fields`](../tests/recommender/test_selection.py#L83) — `tests/recommender/test_selection.py:83`

- Only contract fields reach the LLM.  
  ↳ `assert "subcategory" not in prompt and "opening_windows" not in prompt`
- The preferences the LLM must respect are in the prompt.  
  ↳ `for key in ("interests", "budget", "weather_condition", "must_visit", "preferred_categories"):`

### [`test_invalid_reply_is_retried_once_then_accepted`](../tests/recommender/test_selection.py#L108) — `tests/recommender/test_selection.py:108`

- The invented place never reaches the result.  
  ↳ `assert "munnar_999" not in {r.poi_id for r in selection.response.recommended_places}`

### [`test_diversity_cap_limits_one_category_when_several_are_listed`](../tests/recommender/test_selection.py#L191) — `tests/recommender/test_selection.py:191`

- 7 visits fit a 09:00-18:00 day -> ceil(7 * 0.6)  
  ↳ `cap = category_cap(user)`
- The must-visit stays and counts towards the cap; the lowest-scored extras go.  
  ↳ `assert "r9" in kept_ids and {"m1", "m2"} <= set(kept_ids)`

### [`test_selection_applies_the_diversity_cap`](../tests/recommender/test_selection.py#L225) — `tests/recommender/test_selection.py:225`

- Only worship sites were returned, so the cap keeps enough to fill the day (7 visits).  
  ↳ `assert cats.count("religious") == 7`

### [`test_cap_never_leaves_days_empty_when_other_categories_are_thin`](../tests/recommender/test_selection.py#L240) — `tests/recommender/test_selection.py:240`

- 3-day heritage + religious + museum trip: 21 visits fit, only 2 museums exist.  
  ↳ `user = prefs(number_of_days=3, preferred_categories=["historical", "religious", "museum"])`
- 21 visits - 2 museums = 19 worship sites (the plain 60% cap would allow only 13).  
  ↳ `assert sum(i.startswith("r") for i in ids) == 19`

### [`test_cache_reuses_a_validated_live_reply`](../tests/recommender/test_selection.py#L264) — `tests/recommender/test_selection.py:264`

- The validator still runs on a cache hit.  
  ↳ `assert "recommend.validate" in hook.stages()`

### [`test_visit_estimate_follows_candidate_durations`](../tests/recommender/test_selection.py#L314) — `tests/recommender/test_selection.py:314`

- median 45 + 15 travel  
  ↳ `short = [{"visit_duration_minutes": m} for m in (30, 45, 45, 45, 75)]`
- median 120 + 15  
  ↳ `long = [{"visit_duration_minutes": m} for m in (90, 120, 150)]`
- 09:00-18:00 = 540 min: 9 short stops a day vs 4 long ones; 3 days.  
  ↳ `assert visits_needed(prefs(number_of_days=3), short) == 27`

### [`test_short_worship_stops_raise_the_cap_and_the_request`](../tests/recommender/test_selection.py#L328) — `tests/recommender/test_selection.py:328`

- 60-min slots -> 9 a day -> 27 visits: cap ceil(27 * 0.6) = 17 (was 13 with the fixed 75-min slot).  
  ↳ `assert category_cap(user, worship) == 17`

### [`test_gemini_timeout_falls_back_to_canned_and_is_labelled`](../tests/recommender/test_selection.py#L350) — `tests/recommender/test_selection.py:350`

- One call with the 45 s limit, no retry, then the labelled canned ranking.  
  ↳ `assert len(calls) == 1 and calls[0]["timeout"] == live.TIMEOUT_S == 45`

---

## `tests/recommender/test_shortlist.py`

### [`poi`](../tests/recommender/test_shortlist.py#L9) — `tests/recommender/test_shortlist.py:9`

- Spread around Munnar town so distance does not decide the tests.  
  ↳ `"latitude": 10.0889 + int(poi_id[-3:]) * 0.001,`

### [`prefs`](../tests/recommender/test_shortlist.py#L35) — `tests/recommender/test_shortlist.py:35`

- Tuesday  
  ↳ `"start_date": "2026-11-03",`

### [`test_requested_categories_get_the_higher_cap`](../tests/recommender/test_shortlist.py#L74) — `tests/recommender/test_shortlist.py:74`

- nature and viewpoint are preferred categories.  
  ↳ `assert sl.SHORTLIST_CATEGORY_CAP < counts["nature"] <= sl.SHORTLIST_REQUESTED_CATEGORY_CAP`
- 45+ places match, so no unrelated filler is added.  
  ↳ `assert result.stats["topup"] == 0`

### [`test_unrequested_categories_keep_the_normal_cap`](../tests/recommender/test_shortlist.py#L86) — `tests/recommender/test_shortlist.py:86`

- "photography" matches viewpoints by interest, but only nature is a preferred category.  
  ↳ `result = build_shortlist(prefs(interests=["photography"], preferred_categories=["nature"]), dataset(`

### [`test_budget_counts_the_whole_group`](../tests/recommender/test_shortlist.py#L102) — `tests/recommender/test_shortlist.py:102`

- Per-day budget 2500: 800 fits for 2 people, not for 4.  
  ↳ `assert build_shortlist(prefs(group_size=2), rows).stats["dropped"]["over_budget"] == 0`

### [`test_must_visit_is_always_included_even_if_filtered`](../tests/recommender/test_shortlist.py#L137) — `tests/recommender/test_shortlist.py:137`

- Closed every trip day, above the per-day budget and 300 km away.  
  ↳ `poi("x001", "leisure", "Far Expensive Park", entry_cost=99999, latitude=12.8,`

### [`test_indoor_reserve_is_present_and_prefers_museums`](../tests/recommender/test_shortlist.py#L148) — `tests/recommender/test_shortlist.py:148`

- Outdoor-only interests: the museums would not be shortlisted on relevance.  
  ↳ `result = build_shortlist(prefs(), dataset())`

### [`test_result_limits_ask_for_two_to_three_times_the_visits`](../tests/recommender/test_shortlist.py#L194) — `tests/recommender/test_shortlist.py:194`

- Never more than the shortlist holds.  
  ↳ `assert result_limits(prefs(number_of_days=days), 10) == (10, 10)`

---

## `tests/recommender/test_validator.py`

### [`test_missing_mandatory_poi_is_rejected`](../tests/recommender/test_validator.py#L5) — `tests/recommender/test_validator.py:5`

- Tea Museum is recommended, but Mattupetty Dam is missing.  
  ↳ `bad_result = {`

---

## `tests/test_clustering.py`

### Module — [tests/test_clustering.py](../tests/test_clustering.py)

- Three towns ~25-30 km apart, 6 places each (about 1 km spread inside a town).  
  ↳ `TOWNS = {"n": (10.25, 77.06), "e": (10.09, 77.30), "s": (9.90, 77.06)}`

### [`test_clusters_follow_geography_and_capacity`](../tests/test_clustering.py#L28) — `tests/test_clustering.py:28`

- Each group is exactly one town.  
  ↳ `assert sorted({p.id[0] for p in g}.pop() for g in groups if len({p.id[0] for p in g}) == 1) == ["e",`

---

## `tests/test_fetch_engine.py`

### Module — [tests/test_fetch_engine.py](../tests/test_fetch_engine.py)

> Offline tests for fetch_engine (no network, no database). Run with:
> python -m unittest tests.test_fetch_engine -v      (or: pytest tests/test_fetch_engine.py)

### [`DedupTests.test_tier2_spatial_plus_name`](../tests/test_fetch_engine.py#L73) — `tests/test_fetch_engine.py:73`

- a+b merged; far and diff separate  
  ↳ `self.assertEqual(len(pois), 3)`

### [`DedupTests.test_tier3_same_name_with_wikidata_within_2km`](../tests/test_fetch_engine.py#L82) — `tests/test_fetch_engine.py:82`

- ~1.1 km  
  ↳ `wd = RawPOI("wikidata", "Q1", "Meesapulimala", 10.0099, 77.0, wikidata_id="Q1")`
- ~5.5 km  
  ↳ `far = RawPOI("wikidata", "Q2", "Meesapulimala", 10.05, 77.0, wikidata_id="Q2")`

### [`DedupTests.test_tier3_generic_names_without_wikidata_stay_separate`](../tests/test_fetch_engine.py#L91) — `tests/test_fetch_engine.py:91`

- ~550 m  
  ↳ `b = RawPOI("osm", "node/2", "photo point", 10.005, 77.0, osm_id="node/2")`

### [`CategorizeTests.test_rules`](../tests/test_fetch_engine.py#L114) — `tests/test_fetch_engine.py:114`

- tourism=attraction alone is ambiguous  
  ↳ `self.assertIsNone(cats["Mystery Spot"])`

### [`CategorizeTests.test_rules_match_wikidata_labels_with_spaces`](../tests/test_fetch_engine.py#L124) — `tests/test_fetch_engine.py:124`

- Wikidata-only POIs carry "national park", not OSM's "national_park"; must not fall through to "park".  
  ↳ `poi = SimpleNamespace(name="Some Shola", hints=["National Park"])`

### [`CategorizeTests.test_llm_may_answer_skip_and_place_is_dropped`](../tests/test_fetch_engine.py#L153) — `tests/test_fetch_engine.py:153`

- Rule-less places sent to the LLM, in order: Mattupetty Dam, Mystery Spot.  
  ↳ `with mock.patch.object(llm_categorize, "_call_gemini", return_value={0: "natural_landscape", 1: "ski`

### [`CategorizeTests.test_llm_fallback_fills_only_unresolved`](../tests/test_fetch_engine.py#L173) — `tests/test_fetch_engine.py:173`

- rule result untouched  
  ↳ `self.assertEqual(cats["Tea Museum"], "museum_gallery")`

### [`FilterTests.test_exclusion_reasons`](../tests/test_fetch_engine.py#L184) — `tests/test_fetch_engine.py:184`

- Acronyms must be upper case; ordinary words containing "hs" are kept.  
  ↳ `self.assertIsNone(filters.exclusion_reason("Ghss viewpoint road"))`

### [`FilterTests.test_real_places_are_kept`](../tests/test_fetch_engine.py#L198) — `tests/test_fetch_engine.py:198`

- whole words only: "Workshop" is not "shop"  
  ↳ `"Workshop Church"):`

### [`ExportTests.test_recommender_schema_matches_poi_model`](../tests/test_fetch_engine.py#L214) — `tests/test_fetch_engine.py:214`

- ambiguous tourism=attraction POIs excluded  
  ↳ `self.assertEqual(len(rows), 2)`

---

## `tests/test_local_search.py`

### Module — [tests/test_local_search.py](../tests/test_local_search.py)

> Comprehensive integration-style tests for the tour planner Local Search.
>
> Run from the project root:
>     python -m pytest -v tests/test_local_search.py
>
> These tests use deterministic synthetic travel times (not a live OSRM call),
> so they are repeatable and do not require an internet connection.

- Monday  
  ↳ `TEST_DATE = date(2026, 10, 12)`

### [`make_matrix`](../tests/test_local_search.py#L81) — `tests/test_local_search.py:81`

- Current insertion.py accesses travel records by dictionary keys. Keep fixtures in that runtime format until the project standardizes on either TravelInfo objects or dictionaries end-to-end.  
  ↳ `matrix[(source.id, destination.id)] = {`

### [`test_real_travel_matrix_builder_is_compatible_with_route_rebuild`](../tests/test_local_search.py#L156) — `tests/test_local_search.py:156`

> Integration contract: production matrix output must work with the scheduler.
>
> This currently exposes a known mismatch: build_travel_matrix returns
> TravelInfo dataclass objects, while phase2/insertion.py indexes each value
> as a dictionary (travel_info["travel_time_minutes"]). Keep this test so the
> integration regression is visible until that interface is standardized.

- This should work after the TravelMatrix/route-rebuild contract is fixed.  
  ↳ `route = make_route([a, b], request, real_matrix)`

### [`test_opening_hours_are_respected_when_candidate_order_is_rebuilt`](../tests/test_local_search.py#L316) — `tests/test_local_search.py:316`

- B can only be visited 09:00-10:00. The original order is feasible, but moving B after long C should be rejected by rebuild_route.  
  ↳ `a = make_poi("A", duration=10)`
- Every visit in the returned route must have a valid, non-negative duration.  
  ↳ `assert all(v.departure_time >= v.arrival_time for v in result.best_route.visits)`

---

## `tests/test_phase1_dummy.py`

### Module — [tests/test_phase1_dummy.py](../tests/test_phase1_dummy.py)

- Values are deliberately controlled so that we can observe whether Phase 1 chooses a sensible route instead of simply following POI preference order.  
  ↳ `travel_times = {`

---

## `tests/test_phase1_multiday.py`

### Module — [tests/test_phase1_multiday.py](../tests/test_phase1_multiday.py)

> PHASE 1 — MULTI-DAY AND MANDATORY POI TESTS
>
> Purpose:
>     Verify that mandatory POIs are not lost simply because
>     they cannot fit on the first day.
>
> Scenarios:
>     1. Mandatory POIs fit on separate days.
>     2. Mandatory POIs cannot fit anywhere.
>     3. Optional POIs must not replace mandatory POIs.

- TEST 1 MANDATORY POIS FIT ACROSS MULTIPLE DAYS  
  ↳ `def test_mandatory_distribution():`
- TEST 2 MANDATORY POIS IMPOSSIBLE  
  ↳ `def test_impossible_mandatory():`
- TEST 3 OPTIONAL POIS MUST NOT REPLACE MANDATORY POIS  
  ↳ `def test_optional_does_not_replace_mandatory():`
- TEST 4 NO OPTIONAL POIS  
  ↳ `def test_only_mandatory():`
- TEST 5 EMPTY POI LIST  
  ↳ `def test_empty_pois():`

### [`build_matrix`](../tests/test_phase1_multiday.py#L46) — `tests/test_phase1_multiday.py:46`

> Build a complete directed dummy travel matrix.
>
> The production TravelMatrix is:
>
>     Dict[Tuple[str, str], TravelInfo]
>
> Therefore every source -> destination pair is stored
> using a tuple key.

### [`scheduled_ids`](../tests/test_phase1_multiday.py#L66) — `tests/test_phase1_multiday.py:66`

> Return all POI IDs scheduled anywhere in the itinerary.

### [`test_impossible_mandatory`](../tests/test_phase1_multiday.py#L184) — `tests/test_phase1_multiday.py:184`

- At least one mandatory POI must be recognized.  
  ↳ `assert (`

---

## `tests/test_phase1_stress.py`

### Module — [tests/test_phase1_stress.py](../tests/test_phase1_stress.py)

- TEST 1 MANDATORY POI PRESERVATION  
  ↳ `def test_mandatory_preservation():`
- TEST 2 BUDGET CONSTRAINT  
  ↳ `def test_budget_constraint():`
- TEST 3 TIGHT TIME WINDOW  
  ↳ `def test_tight_time_budget():`
- TEST 4 LONG DISTANCE SHOULD MATTER  
  ↳ `def test_distance_aware_insertion():`
- TEST 5 RETURN TO START  
  ↳ `def test_return_to_start():`
- TEST 6 MULTI-DAY CAPACITY  
  ↳ `def test_multi_day_distribution():`
- TEST 7 ZERO POIS  
  ↳ `def test_empty_input():`
- TEST 8 DUPLICATE INPUT POIS  
  ↳ `def test_duplicate_pois():`
- TEST 9 COMBINED CONSTRAINTS  
  ↳ `def test_combined_constraints():`
- TEST 10 VERY TIGHT SCHEDULE + MANDATORY  
  ↳ `def test_impossible_combination():`

### [`build_matrix`](../tests/test_phase1_stress.py#L17) — `tests/test_phase1_stress.py:17`

> Complete directed dummy travel matrix.
>
> Every A -> B and B -> A pair is included because Phase 1
> evaluates different insertion positions.

### [`test_distance_aware_insertion`](../tests/test_phase1_stress.py#L308) — `tests/test_phase1_stress.py:308`

- Make A -> B -> C geographically efficient.  
  ↳ `set_travel(matrix, "A", "B", 5, 2)`
- A -> C is deliberately expensive.  
  ↳ `set_travel(matrix, "A", "C", 60, 40)`

### [`test_combined_constraints`](../tests/test_phase1_stress.py#L492) — `tests/test_phase1_stress.py:492`

- Create meaningful geographic differences.  
  ↳ `set_travel(matrix, "MUST", "FORT", 10, 3)`

---

## `tests/test_phase2_alns.py`

### Module — [tests/test_phase2_alns.py](../tests/test_phase2_alns.py)

- Reuse the already-tested real-world test helpers.  
  ↳ `from tests.test_phase2_repair import (`
- TEST 1 BASIC ALNS EXECUTION  
  ↳ `def test_basic_alns():`
- TEST 2 MANDATORY POI PRESERVATION  
  ↳ `def test_mandatory_preservation():`
- TEST 3 LOCKED POI PROTECTION  
  ↳ `def test_locked_poi():`
- TEST 4 COMPLETED VISIT PROTECTION  
  ↳ `def test_completed_visit():`
- TEST 5 BUDGET CONSTRAINT  
  ↳ `def test_budget_constraint():`
- TEST 6 TIGHT DAILY CAPACITY  
  ↳ `def test_tight_daily_capacity():`
- TEST 7 DUPLICATE CANDIDATES  
  ↳ `def test_duplicate_candidates():`
- TEST 8 IMPOSSIBLE CANDIDATE  
  ↳ `def test_impossible_candidate():`
- TEST 9 TRAVEL-TIME PRESSURE  
  ↳ `def test_travel_time_pressure():`
- TEST 10 MULTI-DAY INDEPENDENT ALNS  
  ↳ `def test_multi_day():`
- TEST 11 EMPTY CANDIDATE POOL  
  ↳ `def test_empty_candidates():`
- TEST 12 ALL VISITS PROTECTED  
  ↳ `def test_all_visits_protected():`
- TEST 13 OPERATOR WEIGHT ADAPTATION  
  ↳ `def test_operator_weight_adaptation():`
- TEST 14 REPRODUCIBILITY  
  ↳ `def test_reproducibility():`
- TEST 15 DIVERSIFICATION ACROSS SEEDS  
  ↳ `def test_diversification():`
- TEST 16 OBJECTIVE RECALCULATION  
  ↳ `def test_objective_recalculation():`
- TEST 17 BEST SOLUTION RETENTION  
  ↳ `def test_best_solution_retention():`
- TEST 18 COMBINED MANDATORY + BUDGET + TIME  
  ↳ `def test_combined_constraints():`
- TEST 19 HIGH PREFERENCE VS HIGH TRAVEL COST  
  ↳ `def test_preference_vs_travel():`
- TEST 20 HIGH MONETARY COST  
  ↳ `def test_monetary_cost_objective():`
- TEST 21 SMALL DESTROY COUNT  
  ↳ `def test_small_destroy_count():`
- TEST 22 LARGE DESTROY COUNT  
  ↳ `def test_large_destroy_count():`
- TEST 23 ALNS DISPATCHER  
  ↳ `def test_alns_dispatcher():`
- TEST 24 REPEATED REAL-WORLD REPLANNING  
  ↳ `def test_repeated_replanning():`
- TEST 25 FULL REAL-WORLD CHAOS SCENARIO  
  ↳ `def test_full_real_world_chaos():`

### [`test_mandatory_preservation`](../tests/test_phase2_alns.py#L177) — `tests/test_phase2_alns.py:177`

- Start with a deliberately incomplete route. ALNS/repair must restore the mandatory POI.  
  ↳ `route = base_route(`

### [`test_completed_visit`](../tests/test_phase2_alns.py#L308) — `tests/test_phase2_alns.py:308`

- Mark the actual scheduled visit as completed/frozen.  
  ↳ `completed_visit = next(`

### [`test_tight_daily_capacity`](../tests/test_phase2_alns.py#L442) — `tests/test_phase2_alns.py:442`

- Four hours cannot contain BASE + all three 2-hour visits.  
  ↳ `assert len(result.best_route.visits) < 4`

### [`test_travel_time_pressure`](../tests/test_phase2_alns.py#L608) — `tests/test_phase2_alns.py:608`

- Very expensive travel to FAR.  
  ↳ `matrix[("BASE", "FAR")] = {`

### [`test_all_visits_protected`](../tests/test_phase2_alns.py#L804) — `tests/test_phase2_alns.py:804`

- Freeze both visits.  
  ↳ `for visit in route.visits:`

### [`test_operator_weight_adaptation`](../tests/test_phase2_alns.py#L856) — `tests/test_phase2_alns.py:856`

- At least one operator weight should have moved from its normalized initial value.  
  ↳ `default_destroy = {`

### [`test_combined_constraints`](../tests/test_phase2_alns.py#L1167) — `tests/test_phase2_alns.py:1167`

- Start without the mandatory POI so this test exercises ALNS mandatory restoration instead of Phase-1 insertion.  
  ↳ `route = base_route(`

### [`test_repeated_replanning`](../tests/test_phase2_alns.py#L1521) — `tests/test_phase2_alns.py:1521`

- Simulate several disruptions / replanning cycles.  
  ↳ `current = route`

### [`test_full_real_world_chaos`](../tests/test_phase2_alns.py#L1578) — `tests/test_phase2_alns.py:1578`

- Simulate severe traffic to expensive / distant POIs.  
  ↳ `matrix[(`
- Start with the completed commitment only. The mandatory POI is intentionally missing so ALNS must restore it.  
  ↳ `route = base_route(`
- Freeze completed museum.  
  ↳ `completed_visit = next(`
- Mandatory anchor must survive.  
  ↳ `assert "MANDATORY_FORT" in ids`
- Completed visit must survive.  
  ↳ `assert "COMPLETED_MUSEUM" in ids`
- No duplicate POIs.  
  ↳ `assert_no_duplicates(result)`
- Budget must remain valid.  
  ↳ `assert (`
- Impossible attraction must not be forced.  
  ↳ `assert "IMPOSSIBLE" not in ids`
- Extremely expensive attraction must not violate budget.  
  ↳ `assert "EXPENSIVE" not in ids`
- Search must actually execute.  
  ↳ `assert result.iterations == 120`
- History should contain initial + iterations.  
  ↳ `assert len(result.history) == 121`
- Operator weights should remain valid.  
  ↳ `assert_weights_valid(result)`

---

## `tests/test_phase2_destroy.py`

### Module — [tests/test_phase2_destroy.py](../tests/test_phase2_destroy.py)

- TEST 1 LOCKED VISITS MUST NEVER BE REMOVED  
  ↳ `def test_locked_protection():`
- TEST 2 COMPLETED VISITS MUST NEVER BE REMOVED  
  ↳ `def test_completed_protection():`
- TEST 3 MANDATORY POIS MUST NEVER BE REMOVED  
  ↳ `def test_mandatory_protection():`
- TEST 4 POI-LEVEL LOCK MUST ALSO BE PROTECTED  
  ↳ `def test_poi_lock():`
- TEST 5 REMOVAL COUNT  
  ↳ `def test_removal_count():`
- TEST 6 RANDOM REMOVAL SHOULD EXPLORE DIFFERENT NEIGHBORHOODS  
  ↳ `def test_random_exploration():`
- TEST 7 WORST REMOVAL MUST CONSIDER MORE THAN LLM SCORE  
  ↳ `def test_worst_removal():`
- TEST 8 RELATED REMOVAL  
  ↳ `def test_related_removal():`
- TEST 9 ALL VISITS PROTECTED  
  ↳ `def test_all_protected():`
- TEST 10 EMPTY ROUTE  
  ↳ `def test_empty_route():`
- TEST 11 AFFECTED CHUNK / LIVE REPLANNING  
  ↳ `def test_affected_chunk():`
- TEST 12 REMOVED VISITS MUST BE PRESERVED FOR REPAIR  
  ↳ `def test_repair_information_preserved():`
- TEST 13 OPERATOR DISPATCH  
  ↳ `def test_operator_dispatch():`
- TEST 14 MANDATORY + LOCKED + COMPLETED COMBINATION  
  ↳ `def test_combined_protection():`

### [`test_locked_protection`](../tests/test_phase2_destroy.py#L183) — `tests/test_phase2_destroy.py:183`

- Lock POI B at the Visit level.  
  ↳ `route.visits[1].locked = True`

### [`test_worst_removal`](../tests/test_phase2_destroy.py#L386) — `tests/test_phase2_destroy.py:386`

- Make F extremely expensive in travel/time terms.  
  ↳ `route.visits[5].travel_distance_from_previous = 100.0`
- Give it a reasonable preference score so that this is NOT simply a lowest-LLM-score test.  
  ↳ `route.visits[5].poi.preference_score = 8.0`

### [`test_affected_chunk`](../tests/test_phase2_destroy.py#L527) — `tests/test_phase2_destroy.py:527`

- C is the affected POI and should be in the local destroyed region unless protected.  
  ↳ `assert "C" in result.removed_poi_ids`
- Far-away POIs such as A/F should not suddenly be destroyed simply because a local disruption happened.  
  ↳ `assert "A" not in result.removed_poi_ids`

### [`test_combined_protection`](../tests/test_phase2_destroy.py#L653) — `tests/test_phase2_destroy.py:653`

- A = mandatory B = locked C = completed D/E/F = removable  
  ↳ `route.visits[1].locked = True`

---

## `tests/test_phase2_repair.py`

### Module — [tests/test_phase2_repair.py](../tests/test_phase2_repair.py)

- TEST 1 GREEDY REPAIR  
  ↳ `def test_greedy_repair():`
- TEST 2 REGRET-2  
  ↳ `def test_regret_2():`
- TEST 3 REGRET-3  
  ↳ `def test_regret_3():`
- TEST 4 RANDOM REPAIR DIVERSIFICATION  
  ↳ `def test_random_diversification():`
- TEST 5 DUPLICATE CANDIDATES  
  ↳ `def test_duplicate_candidates():`
- TEST 6 ALREADY-SCHEDULED POI  
  ↳ `def test_already_scheduled():`
- TEST 7 EMPTY CANDIDATE LIST  
  ↳ `def test_empty_candidates():`
- TEST 8 IMPOSSIBLE CANDIDATE  
  ↳ `def test_impossible_candidate():`
- TEST 9 BUDGET CONSTRAINT  
  ↳ `def test_budget():`
- TEST 10 TIGHT DAILY TIME CAPACITY  
  ↳ `def test_tight_time():`
- TEST 11 MANDATORY POI REPAIR  
  ↳ `def test_mandatory_repair():`
- TEST 12 LOCKED POI PROTECTION  
  ↳ `def test_locked_poi():`
- TEST 13 COMPLETED VISIT PRESERVATION  
  ↳ `def test_completed_visit():`
- TEST 14 MULTI-DAY REPAIR  
  ↳ `def test_multi_day():`
- TEST 15 TRAVEL-AWARE REPAIR  
  ↳ `def test_travel_aware():`
- TEST 16 MAX INSERTIONS  
  ↳ `def test_max_insertions():`
- TEST 17 OBJECTIVE RECALCULATION  
  ↳ `def test_objective_recalculation():`
- TEST 18 DISPATCHER  
  ↳ `def test_dispatcher():`
- TEST 19 ALL CANDIDATES INFEASIBLE  
  ↳ `def test_all_infeasible():`
- TEST 20 COMBINED REAL-WORLD SCENARIO  
  ↳ `def test_combined_real_world():`

### [`build_matrix`](../tests/test_phase2_repair.py#L83) — `tests/test_phase2_repair.py:83`

> Build a complete directed travel matrix.
>
> We intentionally create BOTH directions for every pair.
> This prevents missing-road-data failures from hiding inside
> repair tests.

### [`base_route`](../tests/test_phase2_repair.py#L146) — `tests/test_phase2_repair.py:146`

> Build a test route.
>
> Most tests require a valid starting route. The mandatory-repair
> tests intentionally start with a route that is missing a required
> POI, so those tests opt into allow_violations=True and let
> repair.py fix the missing requirement.

### [`test_tight_time`](../tests/test_phase2_repair.py#L590) — `tests/test_phase2_repair.py:590`

- The 4-hour day cannot contain all three 2-hour visits plus travel.  
  ↳ `assert len(result.route.visits) < 3`

### [`test_completed_visit`](../tests/test_phase2_repair.py#L756) — `tests/test_phase2_repair.py:756`

- A completed/frozen visit must remain in the route.  
  ↳ `visit = route.visits[0]`

### [`test_travel_aware`](../tests/test_phase2_repair.py#L906) — `tests/test_phase2_repair.py:906`

- Make the far POI significantly more expensive to reach.  
  ↳ `matrix[("A", "FAR")] = {`

---

## `tests/test_scheduler_e2e.py`

### [`test_schedule_trip_and_replan_end_to_end`](../tests/test_scheduler_e2e.py#L15) — `tests/test_scheduler_e2e.py:15`

- Test dynamic replanning on sudden rain  
  ↳ `rain_disruption = Disruption(`

---

## v1 scheduler (P1, 2026-11-02): `timeline.py`, `reorder.py`, `edit_ops.py`, route quality

- **Anchors.** `timeline.is_time_pinned`: completed visits keep their exact times, locked visits keep their
  arrival (a stop before them must reach them in time, else `anchor_conflict`). `timeline.is_anchor` adds
  user-placed visits (`Visit.added_by == "user"`): they keep their *position* during re-optimisation but are
  re-timed. `retime_day` re-times a day in a given order with these rules; everything else uses `place_visit`.
- **`reorder_exact`** (Held-Karp). Positions of anchors are fixed; the movable stops fill the other positions.
  State = (set of placed stops, last stop); each state keeps Pareto labels (departure time, drive minutes), which
  is exact because a later departure never helps (waiting is allowed). Feasibility first (an infeasible input
  order can come back feasible), then total drive minutes (start leg included, return leg not, matching
  `Route.total_travel_time_minutes`). The input order's drive time is the pruning bound, and a tie keeps the
  input order, so the result is never worse. Above `EXACT_LIMIT` (9) movable stops it falls back to
  `local_search` with user-placed anchors held as locked. Measured: 9 movable stops, worst of 5 random days 213 ms.
- **Route quality** (`scheduler.improve_route_quality`, after local search in `schedule_trip`): exact reorder,
  then, if a leg is still over `MAX_LEG_MINUTES` (45) or driving is over `DAILY_TRAVEL_SHARE_CAP` (0.35) of
  driving + visit minutes, try replacing (or dropping) one movable, non-mandatory stop with a closer pool place
  when that lowers the penalty. What is left becomes a warning ("The drive to X is 64 min (over 45)..."), never a
  failure. The same two terms are penalties in `calculate_route_score` (weights `long_leg`, `travel_share`, both 1.0).
- **Why the score scales were not changed:** with the replayed Gemini scores (all 8) a stop is worth ~9 score
  units against 1 per hour of driving, so preference dominates. Dividing preference by 10 cut driving
  (757 -> 580 min over 9 profile-days) but left profile C day 2 **empty**; penalty weights 5/10 changed nothing
  measurable. The cap and the reorder do the job without that risk (PROGRESS.md section 4, v1 table).
- **`edit_ops.apply_edit`.** Works on a deep copy; each op returns the touched day routes or raises `_Infeasible`
  with machine-readable violations; then `_validate` checks the trip budget (per-day budget x days, because the
  adapter splits the trip budget per day), duplicates across days, and weather windows on pinned stops (warning).
  An infeasible edit returns the *original* itinerary object and stores nothing. `try_insert_in_day` is the
  feasibility function the suggestion engine (P3) injects; it never changes the itinerary.
- **`shift_for_delay`** (KNOWN_ISSUES #19): visits that ended by `since` keep their times, a visit in progress
  ends `minutes` later, the next visit starts no earlier than its old arrival + `minutes`, and later ones follow
  (absorbing waiting time). If the day no longer fits, the movable stop with the lowest preference is dropped
  (preferring a drop that makes the day fit), one at a time, each with a warning.
- **Hooks.** `POI.closed_dates` (per-date closures, code `seasonal_closure`); `TripRequest.weather_windows`
  (`(start, end, WeatherCondition)`; a visit is pushed past a window its POI is unsuitable for);
  `ScoringConfig.time_multiplier(poi, arrival)` multiplies each visit's preference and visit reward (default
  `None` = 1.0, identical scores).

---

## v1 suggestion engine (P3, 2026-11-02): `recommender/suggest.py`

- **No scheduler import, no LLM.** `suggest_replacements(ctx, slot, reason, limit)` scores candidates with data
  only; feasibility (`ctx.feasibility(slot, poi) -> {arrival, departure, extra_minutes, extra_km, extra_cost}` or
  None) and conditions (`ctx.conditions(poi, start, end) -> StopConditions`) are injected. P2 wires
  `edit_ops.try_insert_in_day` and `conditions.evaluate_stop` in.
- **Pool.** `ctx.candidates` minus `in_itinerary`, `rejected` and the removed stop. A candidate is `recommender`
  when it is in `ctx.ranking`, `shortlist` when in `ctx.shortlist_ids` (or when that is None), else `region`. Region
  places are only scored when fewer than 3 shortlist candidates survive every filter.
- **Score** = 0.40 rank + 0.20 detour fit + 0.20 condition fit + 0.10 interest + 0.10 variety, times the session
  category weight. Rank: recommender score / 10; shortlist relevance x 0.8 (`Shortlist.relevance`, interest +
  category over 5); region x 0.6. Variety is 0 for a category already at `service.category_cap`.
- **Hard filters:** infeasible, closed / seasonal closure at the slot time, outdoor inside a rain window
  (`ctx.rain_windows`) or with a high `rain_risk` flag, excluded subcategories, and the reason filters below.
- **Removal reasons persist in `ctx.session_prefs`** (store it with the itinerary lineage): `not_interested`
  excludes the subcategory and halves that category's weight; `been_there` (and `not_interested`) add the place to
  `rejected`; `too_far` halves `SUGGEST_MAX_EXTRA_MINUTES` and makes it a hard limit; `too_crowded` sets
  `prefer_quiet` (quiet +0.15, peak condition x 0.25); `too_expensive` keeps entry cost <= the removed stop's (this
  call only); `other` changes nothing.
- **Text** is a template over data fields ("Open until 17:00 · +6 min drive · indoor, fits the rain window").
  `estimates` lists `entry_cost`, `duration`, `opening_hours` unless an override with a real (URL) source backs them.
  Ties break on `poi_id`.
- **Timing:** engine alone under 5 ms for 60 candidates; with the real `try_insert_in_day` as feasibility 40-50 ms.

## v1 conditions engine (P4, 2026-11-02): `backend/app/conditions/`

- `weather.py`: Open-Meteo hourly (pop, mm, code, visibility, wind, temperature) with a timeout and one retry.
  `get_forecast` labels every date `open-meteo`, `mock` or `climatology`; dates past `FORECAST_HORIZON_DAYS`, and all
  dates when the fetch fails, use the monthly climatology (with a note) unless `WEATHER_FALLBACK=none`.
- `data.py`: loaders for `data/conditions/defaults.json` (category defaults keyed by the recommender vocabulary,
  calendar), `data/climate/<region>.json`, `data/regions/<id>.json` (if present). `poi_meta(poi, defaults)` is the
  condition view of a verified POI dict; `sources` says where each value came from (the override's source, or
  `estimate` for defaults). `poi_repository.apply_overrides` now copies the new override keys onto POI dicts.
- `evaluate.py`: `evaluate_stop` (status open / closes_soon (end within 30 min of closing) / closed / seasonal_closure;
  flags peak, quiet, queue, holiday_crowd, off_season, rain_risk (outdoor only, pop >= 60% medium, mm >= 1.0 high),
  fog_risk (fog-sensitive, visibility < 1000 m), each with `source`), `time_multiplier` (crowd x0.75 / x1.0 / x1.1,
  off-season x0.8; 1.0 without data), `scoring_multiplier(metas, calendar)` (the `ScoringConfig.time_multiplier`
  adapter), `weather_windows` (contiguous rain / heavy rain / storm hours; fog is a flag only, there is no
  WeatherCondition for it). Holidays and school vacations count as weekend days for crowd windows.
- `itinerary.py`: `fetch_forecast` (span `conditions.fetch`) and `build_itinerary_conditions` (span
  `conditions.evaluate`), returning the 2.5 payload validated by `schemas.ConditionsOut`.
- `recommender/shortlist.py`: `trip_day_fit` returns why a place does not fit; a seasonal closure touching any trip
  date drops it (conservative, the scheduler gets no per-date closures from the shortlist yet).

## v1 platform (P2, 2026-11-03): versions, whole-shortlist matrix, edit API

- `services/itinerary_store.py`: `StoredItinerary` gains `version`, `parent_version`, `source`
  (`plan|user_edit|monitor|undo|restore`), `summary`, `created_at`, `restored_from`, `notes` (poi_id -> note),
  `selection` (`ranking`, `shortlist_ids`, `reserve_ids`, `relevance`), `candidates` (shortlist + reserve as scheduler
  POIs), `points` (the matrix's points), `session_prefs` and `rejected` (removal reasons, persisted per lineage),
  `trip_code`. `payload_to_dict` / `assets_to_dict` / `from_dicts` (and `to_dict` / `from_dict`) are explicit and
  round-trip exactly (`services/serialize.py` converts dates, times, sets, enums and dataclasses).
- **Repository contract:** `save(stored, source=, summary=)` treats `stored.version` as the version the write is based
  on; if that is not the head it raises `VersionConflict` (HTTP 409), otherwise it assigns head+1 and
  `parent_version`=head. Versions are immutable; the matrix, routing, selection, candidates and points are stored
  once per itinerary (`save_assets` updates them without a new version, e.g. after `extend_matrix`).
  `InMemoryItineraryRepository` keeps serialised dicts, so every read is a fresh copy.
- **Matrix:** `plan` routes the whole shortlist + reserve + start in one matrix call, so inserting any shortlisted
  place needs no matrix call. `Router.extend_matrix(matrix, new_points, known=...)` adds a place outside it with one
  `/table` call (cached; haversine fallback with a warning). Committing still fetches the changed day's road
  geometry (one cached `/route` call per changed day).
- `services/editing.py` (`EditService`, `app.state.editor`): `edit()` checks `base_version`, runs
  `scheduling.edit_ops.apply_edit` (scheduler ops) or a platform op (`set_note`, `shift_dates`, `set_start`), then
  re-derives route geometry for changed days and the grounding check (`check_itinerary`). Infeasible -> nothing
  stored. `commit:false` returns the same result with the would-be version. `remove_stop` runs
  `recommender.suggest.suggest_replacements` on the new itinerary: candidates are every verified region place,
  feasibility is `edit_ops.try_insert_in_day`, conditions are `conditions.evaluate_stop` with an empty forecast
  (opening hours, seasons, crowds; live weather is P6), rain windows come from `TripRequest.weather_windows`.
  Widening to region places outside the matrix extends it with one call.
- `restore` copies an old version into a new head (`source: restore`); `undo` restores the parent of the head (or,
  after an undo, the parent of the version that undo restored, so undo-undo walks back). Session prefs and
  rejections are kept from the head.
- `services/pg_store.py`: `PostgresItineraryRepository` (psycopg 3) on `schema_orbis.sql` (orbis_* only, RLS on, no
  policies); writes take `pg_advisory_xact_lock(hashtext(id))` so the head check and insert are atomic;
  `orbis_itinerary_stops` rows carry the region's UTC offset. `make_repository()` picks `ITINERARY_STORE` and falls
  back to memory with a warning. Never run against a real database yet.

## v1 monitor (P6, 2026-11-20): impacts, consent-gated proposals, LangGraph, n8n

Ported from Lakshmi Krishna V R's standalone prototype (origin/lakshmi-new, agentic_ai/); credited in the module
docstrings. Fixed on the way: impacts match by poi_id and time, not location name; the hard-coded "Tea Garden Visit"
replanner is gone (proposals are dry runs of the backend's own scheduler); the validate loop is capped.

- `monitor/impact.py`: `analyse(itinerary, snapshot, now)` -> `Impact`s for stops that are not done and start within
  `MONITOR_LOOKAHEAD_HOURS`. Rain: outdoor `rain: avoid` stop overlaps an hour with pop >= 60% or >= 1.0 mm/h
  (medium; high from 5 mm/h or with 2+ stops that day). Fog: `fog_sensitive` and visibility < 1000 m (medium).
  Closure: manual (`orbis_closures`), curated or seasonal (high; no weather advice for a closed stop). Delay: from a
  report (medium). Peak: a `high` crowd window with a quieter hour the same day (low; proposed only with
  `MONITOR_PROPOSE_PEAK`). `group_impacts` (day + kind; closures per place), `signature`, `to_disruptions`.
- `monitor/service.py` (`app.state.monitor`): snapshot (forecast via `conditions.fetch_forecast`, metas, calendar,
  manual closures), lifecycle (pending -> superseded when the head moved, expired once the first affected stop's
  arrival passed), dedup (same signature pending/accepted within `PROPOSAL_DEDUP_HOURS`, or ever declined, is
  skipped), propose, validate, accept, decline, closures.
- **Propose strategies.** Attempt 1 for rain: remove the rained-on stops (normal request), re-time the day with the
  forecast rain windows on the request (`optimise_day`, so outdoor stops move out of them), put the removed stops back
  outside the rain if they fit, fill the gap from the stored validated ranking (`try_insert_in_day`); all P1 edit ops,
  nothing invented. Other kinds, and attempt 2: `PlannerService.replan(consent=True)` in a sandbox repository
  (`InMemoryItineraryRepository.seed`), one replan per impact group, next scheduler seed per attempt. Delay:
  `shift_for_delay`. Protected stops (locked, completed, user-placed, mandatory) are never in the affected set. A stop
  put back keeps its `added_by`; only new places are `monitor`.
- **Validate**: the backend's itinerary check (violations) plus re-running `analyse` on the preview: no actionable
  impact of a handled kind may remain on a stop the monitor could move. `MONITOR_MAX_RETRIES` is the total number of
  propose attempts (default 2), then the graph ends with "no change" and a warning.
- `monitor/graph.py`: LangGraph `ingest -> impact -> decide -> propose -> validate -> notify` (conditional edges
  decide->notify when skipped, validate->propose on failure); one `monitor.*` span per node, plus `monitor.tick`
  around a tick/check/delay and `monitor.accept` / `monitor.decline`.
- `monitor/explain.py`: deterministic text from impacts, changes and delta; with `MONITOR_EXPLAIN=llm` Gemini rewords
  it and the reply is rejected unless it is `{"explanation"}` JSON, <= 400 chars, names no region place outside the
  proposal and has no number that is not in the facts.
- Accept stores the previewed itinerary itself (what you saw is what you get) as a new version with
  `source: monitor`, after the base_version and status checks. A delay with `commit: true` is stored as `user_edit`.
- `monitor/store.py`: proposals (`payload` = the whole proposal incl. the preview payload) and closures, in memory or
  in `orbis_proposals` / `orbis_closures` when `ITINERARY_STORE=postgres` (untested on a real database).
- Hooks outside the lane: `replan()` accepts `disruption["affected_poi_ids"]` (the monitor decides which stops are
  affected); `InMemoryItineraryRepository.seed()`; `ids()` on both repositories (tick with no ids).

## v1 hardening (P8, 2026-11-20)

- `dashboard/scripts/e2e-demo.mjs` (`npm run test:e2e:demo`): the V1_PLAN section 10 demo as one Playwright run
  against a running backend. Targets come from the plan the backend returns; the infeasible cross-day move, the
  place to add and the stay change are found by asking the backend for previews first, so the run does not depend on
  one dataset. Waits for a new version poll the API from Node (Playwright's `waitForFunction` treats an async
  predicate's Promise as truthy, so it would not wait).
- The dashboard polls pending proposals every 10 s (`PROPOSAL_POLL_MS`): a tick from n8n shows up quickly enough
  for a live demo; the call is a cheap local read.

## Pipeline page (2026-11-20)

- **Every API call is a trace.** `observability.TraceMiddleware` (plain ASGI, registered in `main.py`) opens one
  `http.request` span per request (input `{method, path, query}`, output `{status}`; 5xx -> status `error`) and
  returns the trace id in `X-Trace-Id` (exposed to the browser through CORS). `trace()` now joins a trace that is
  already bound, so the planner, editor and monitor spans of a request nest under its `http.request` span (and the
  monitor's sandbox replans nest under `monitor.propose`). `/api/traces`, `/trace`, `/ws/*` and the docs pages are
  not traced, so reading traces does not fill the ring buffer.
- `GET /api/providers` (`api/providers.py`): one entry per provider (ranking, routing, weather, store, monitor,
  places, scheduler) with `mode {env, current, options}`, `fallback`, `status` (`ok | warning | error`), a note,
  non-secret details (keys only as configured / not set) and the trace `stages` it powers. `switching: "restart"`:
  today a provider is switched by its env var and a restart; a later switch endpoint can take the same shape.
- Dashboard `src/pipeline/`: `model.ts` (group spans into requests, tree, flow steps with repeats merged, provider
  and fallback detection from span meta, stage stats), `useTraces.ts` (GET /api/traces then WS /ws/traces, polling
  every 5 s if the socket fails; pause holds new spans; `?mock=1` uses `exampleTraces.json`, a recorded real session),
  `ProviderMap` (cards in pipeline order with usage from the spans; detail with options, env var and stages),
  `TraceView` (flow graph: flat steps left to right, a step that called others is a full-width group; waterfall on
  one time axis), `SpanInspector` (what the stage does, provider used, ids, parent/children links, collapsible
  input/output/meta JSON with copy), `RequestList` (search, hide polling, problems only, stage filter) and stage stats.
- Pipeline CSS classes for state use an `is-` prefix (`is-error`, `is-fallback`, `is-warning`): `styles.css` has a
  global `.error` banner style that would otherwise apply.
- The dashboard stops polling proposals when the backend answers 404 for the plan (e.g. after a restart with the
  in-memory store) and says so once.

## Agent: environmental updates (v1-complete)

- `agentic_ai/` is Lakshmi Krishna V R's LangGraph prototype (origin/lakshmi-new), rebuilt on the real services. It
  keeps the node names, the state keys and `/environmental-update`. Routes are mounted in `backend/app/main.py`:
  `POST /api/agent/environmental-update` (alias `/environmental-update`) and `GET /api/agent/graph`.
- Graph: impact_analyzer -> constraint_generator -> apply_constraints -> replanner -> validator -> notify.
  - The replanner is `backend.app.monitor.graph.run_check(..., dry_run=True, lookahead_hours=<rest of trip>)`.
  - The agent's validator checks the result before `notify` stores it as a pending proposal.
  - An invalid plan becomes `rejected` and is not stored.
  - Every node is an `agent.*` span inside the request's trace.
- Places are resolved by poi_id or exact (case-insensitive) name against the region's verified list. An unknown or
  ambiguous name is a 422. Agent closures are stored with `source: "agent"`; a repeat with the same window is not
  added again; `status: "open"` deletes the agent's closures for that place. Reported rain sets the monitor's mock
  forecast, so it is accepted only with `WEATHER_MODE=mock`.
- Monitor change: `ConditionSnapshot.lookahead_hours`, `MonitorService.snapshot(..., lookahead_hours)` and
  `run_check(..., lookahead_hours)` override `MONITOR_LOOKAHEAD_HOURS` for one check. Without them, nothing changes.
- Dashboard: "Report a closure" in the conditions panel (live backend only, `EditBackend.reportClosure`), stage
  labels for `agent.*` on the Pipeline page, and `agent.*` stages on the monitor provider.
- Tests: `tests/agentic_ai/test_agent.py` (16, offline); Playwright "backend: agent closure report, accept".
  Demo: `python -m agentic_ai.demo`.

## Groups (P7, v1-complete)

- `recommender/group.py` (pure):
  - `check_member_prefs` (≤5 interests, ≤2 starred, pace relaxed|balanced|packed, budget > 0)
  - `merge_preferences`: weights where a star counts 2, normalised; the slowest pace sets the day hours; the minimum budget per person × party size; must-visits as a union with warnings; avoid as a union and a hard exclusion
  - `fits` (category or interest word), `member_satisfaction` (per day, `served` = ≥1 match every day), `fairness_boosts` (+0.3)
- `backend/app/groups/`:
  - `store.py`: InMemory and Postgres `orbis_trips`/`orbis_members` (Postgres not run live)
  - `service.py`:
    - codes from an unambiguous alphabet; tokens stored only as SHA-256 hashes
    - a merged plan with up to 2 fairness re-plans (shortlist boosts first, region capped at 10); keeps the best plan and stores only that one
  - `routes.py`: section 4 routes; 404 for an unknown code, 401 for a bad token, 422 for bad preferences
- `PlannerService.plan` takes `exclude_ids`, `boosts` (0–1 scale, ×10 on the 0–10 scores; an unranked boosted place is added as a candidate), `trip_code` and `save`. `VisitOut` is unchanged; group responses add `fits` per visit and a `group` block.
- Dashboard `src/groups/`:
  - "Just me / With friends" switch; create or join (`?trip=CODE` fills the code)
  - membership kept in localStorage
  - Members panel with invite link, preferences and satisfaction bars
  - trip polled every 10 s, with "new plan / plan changed" banners
  - "Fits Anna, Ravi" chips through `FitsContext`
  - live backend only (no mock)
- Known gap: suggestions and edits do not yet respect a group's "avoid" list (only the plan does).
- Tests: `tests/recommender/test_group.py`, `tests/backend/test_groups_api.py` (23); Playwright "backend: group trip …" and "wrong trip code".
