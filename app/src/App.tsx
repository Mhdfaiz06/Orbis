import { Suspense, lazy, useCallback, useEffect, useReducer, useRef, useState } from "react";
import { useCapabilities } from "@shared/useCapabilities";
import { datePart, earliestStart } from "@shared/clock";
import { bundledPaceProfiles } from "@shared/profile";
import type { Itinerary, PaceProfiles } from "@shared/types";
import { Skeleton } from "./ui/Brand";
import { tripCodeFromUrl } from "./screens/group/groupLogic";
// Tabs load when first opened, so the map (Leaflet / MapLibre) and drag and drop (dnd-kit) are not in the first
// download (docs/webapp/2_DESIGN.md section 12). The service worker precaches every chunk, so offline still works.
const PlanScreen = lazy(() => import("./screens/plan/PlanScreen"));
const ItineraryScreen = lazy(() => import("./screens/itinerary/ItineraryScreen"));
const TripScreen = lazy(() => import("./screens/trip/TripScreen"));
const GroupScreen = lazy(() => import("./screens/group/GroupScreen"));
const MoreScreen = lazy(() => import("./screens/more/MoreScreen"));
// Spec 15 U27: the Launch page paints without the wizard or the map; both load when first needed.
const Wizard = lazy(() => import("./screens/flow/Wizard"));
const Preview = lazy(() => import("./screens/flow/Preview"));
const MapHome = lazy(() => import("./home/MapHome"));
import { IS_MOCK, loadItinerary, paceProfiles, plan, regions, runtime } from "./services";
import { SECTION_SNAP, type Snap } from "./home/sheetLogic";
import Splash from "./shell/Splash";
import { shouldShowSplash } from "./shell/intro";
import Onboarding from "./screens/welcome/Onboarding";
import { useOnline, useSheetSection } from "./shell/hooks";
import { usePoll } from "./shell/usePoll";
import { PROPOSAL_POLL_MS } from "./screens/trip/tripLogic";
import { ClockChip, ModeToast, ModeToggle, ModeWarning } from "./shell/ModeToggle";
import { WeatherChip } from "./shell/WeatherChip";
import { visibleTabs, type TabId } from "./shell/routes";
import { ModeProvider, useAppNow, useAppNowReader, useModeContext } from "./state/ModeContext";
import { TripProvider, useTrip } from "./state/TripContext";
import { deviceStorage, type TripEntry } from "./state/myTrips";
import { applyUpdate, useUpdateAvailable } from "./pwa/register";
import { ConflictDialog, Snackbar, UpdateBar } from "./ui/Feedback";
import Launch from "./screens/flow/Launch";
import { Creating, useLoaded } from "./screens/flow/shared";
import "./screens/flow/flow.css";
import { LAUNCH_HASH, MAP_HASH, parentHash, parseRoute, stepHash, tripHash, type AppRoute, type StepId } from "./logic/appRoutes";
import { readDraft, writeDraft } from "./logic/tripLists";
import { initialWizard, isWizardState, planRegion, toPlanRequest, wizardReducer, wizardSummary, type WizardState } from "./logic/wizard";

/** The hash route, kept current (spec 15 section 2). */
function useAppRoute(): AppRoute {
  const [hash, setHash] = useState(() => window.location.hash);
  useEffect(() => {
    const on = () => setHash(window.location.hash);
    window.addEventListener("hashchange", on);
    window.addEventListener("popstate", on);
    return () => {
      window.removeEventListener("hashchange", on);
      window.removeEventListener("popstate", on);
    };
  }, []);
  return parseRoute(hash);
}

const go = (hash: string) => {
  if (window.location.hash !== hash) window.location.hash = hash;
};
const replaceHash = (hash: string) => {
  window.history.replaceState(window.history.state, "", hash);
  // after the current commit: a child's effect can run before App's listener is attached
  window.setTimeout(() => window.dispatchEvent(new HashChangeEvent("hashchange")), 0);
};

export default function App() {
  const [splash, setSplash] = useState(() => shouldShowSplash(window.location.search, window.location.hash));
  const route = useAppRoute();
  return (
    <TripProvider>
      {route.kind === "intro" ? <Onboarding onDone={() => go(stepHash("where"))} /> : <Screens route={route} />}
      {splash && <Splash onDone={() => setSplash(false)} />}
    </TripProvider>
  );
}

function Screens({ route }: { route: AppRoute }) {
  const caps = useCapabilities(runtime, IS_MOCK);
  return (
    <ModeProvider features={caps.capabilities.features} mock={IS_MOCK}>
      <Router route={route} caps={caps} />
    </ModeProvider>
  );
}

const PLAN_KEY = "orbis.draft.plan";

function readPlanId(): string | null {
  try {
    return window.sessionStorage.getItem(PLAN_KEY);
  } catch {
    return null;
  }
}
function writePlanId(id: string | null) {
  try {
    if (id) window.sessionStorage.setItem(PLAN_KEY, id);
    else window.sessionStorage.removeItem(PLAN_KEY);
  } catch {
    // blocked: a reload of the preview plans again
  }
}

function Router({ route, caps }: { route: AppRoute; caps: ReturnType<typeof useCapabilities> }) {
  const trip = useTrip();
  const features = caps.capabilities.features;
  const now = useAppNow(30000);
  const readNow = useAppNowReader();
  const today = datePart(now);

  // a new wizard starts today when enough of the day is left (by the app clock: the simulator's in Simulation)
  const freshWizard = () => {
    const n = readNow();
    return initialWizard(datePart(n), earliestStart(datePart(n), n) || null);
  };
  // the wizard store: one reducer for all steps, saved to this device on every change (spec 15 section 4)
  const [draftExists, setDraftExists] = useState(() => isWizardState(readDraft(deviceStorage())));
  const [wizard, dispatch] = useReducer(wizardReducer, null, () => {
    const saved = readDraft<WizardState>(deviceStorage());
    return isWizardState(saved) ? saved : freshWizard();
  });
  const touched = useRef(false);
  useEffect(() => {
    if (!touched.current) return;
    writeDraft(deviceStorage(), wizard);
    setDraftExists(true);
  }, [wizard]);
  const act: typeof dispatch = useCallback((a) => {
    touched.current = true;
    dispatch(a);
  }, []);

  // keep the reducer's step in line with the route (Back / Forward / a typed address)
  const routeStep = route.kind === "wizard" ? route.step : null;
  useEffect(() => {
    if (routeStep && routeStep !== wizard.step) act({ type: "go", step: routeStep });
  }, [routeStep, wizard.step, act]);

  // districts and pace numbers load once the planning flow is opened (the map home and Launch do not need them)
  const planningOpen = route.kind === "wizard" || route.kind === "preview" || (route.kind === "launch" && draftExists);
  const [wantPlanning, setWantPlanning] = useState(planningOpen);
  useEffect(() => {
    if (planningOpen) setWantPlanning(true);
  }, [planningOpen]);
  const regionsLoad = useLoaded(() => (wantPlanning ? regions() : new Promise<never>(() => {})), [wantPlanning]);
  const [paces, setPaces] = useState<PaceProfiles>(() => bundledPaceProfiles());
  useEffect(() => {
    if (wantPlanning) void paceProfiles().then(setPaces);
  }, [wantPlanning]);

  // planning and the preview
  const [planned, setPlanned] = useState<{ itinerary: Itinerary; mode: string } | null>(null);
  const [planning, setPlanning] = useState<AbortController | null>(null);
  const [planError, setPlanError] = useState<string | null>(null);
  const [snack, setSnack] = useState<string | null>(null);

  const startPlan = useCallback(async () => {
    const controller = new AbortController();
    setPlanning(controller);
    setPlanError(null);
    setPlanned(null);
    try {
      const nowIso = readNow();
      const slot = wizard.start_date === datePart(nowIso) ? earliestStart(datePart(nowIso), nowIso) || null : null;
      const response = await plan(toPlanRequest(wizard, regionsLoad.data ?? [], slot), controller.signal);
      setPlanned({ itinerary: response.itinerary, mode: response.recommender_mode });
      writePlanId(response.itinerary.itinerary_id);
    } catch (e) {
      const cancelled = (e as { name?: string })?.name === "AbortError";
      const detail = (e as { detail?: string })?.detail;
      setPlanError(cancelled ? "Planning was cancelled." : e instanceof Error ? `${e.message}${detail ? ` ${detail}` : ""}` : "The plan could not be made.");
      if (cancelled) replaceHash(stepHash("extras"));
    } finally {
      setPlanning(null);
    }
  }, [wizard, regionsLoad.data, readNow]);

  // a reload on #/preview: reopen the plan made before (it is on the server; mock: the example)
  useEffect(() => {
    if (route.kind !== "preview" || planned || planning) return;
    const id = readPlanId();
    if (!id) {
      void startPlan();
      return;
    }
    loadItinerary(id)
      .then((itinerary) => setPlanned({ itinerary, mode: "" }))
      .catch(() => void startPlan());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [route.kind]);

  // an invite (?trip=CODE) opens the Group section of the map home, as before
  useEffect(() => {
    if (route.kind === "launch" && tripCodeFromUrl(window.location.search)) replaceHash("#/group");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // #/trip/<id>: open that trip, then the map home
  const openId = route.kind === "open" ? route.id : null;
  useEffect(() => {
    if (!openId) return;
    void trip.open(openId).then(() => replaceHash(MAP_HASH));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openId]);

  const closeWizard = () => {
    writeDraft(deviceStorage(), wizard);
    setDraftExists(true);
    setSnack("Draft saved.");
    go(LAUNCH_HASH);
  };

  if (route.kind === "launch") {
    const draft = draftExists ? readDraft<WizardState>(deviceStorage()) : null;
    const where = draft && isWizardState(draft) ? (regionsLoad.data ?? []).find((r) => r.key === planRegion(draft))?.label ?? planRegion(draft) : null;
    return (
      <>
        <Launch
          draftStep={draft && isWizardState(draft) ? draft.step : null}
          draftWhere={where ?? null}
          onPlan={() => {
            if (!draftExists) {
              touched.current = true;
              dispatch({ type: "restore", state: freshWizard() });
            }
            go(stepHash(draftExists ? wizard.step : "where"));
          }}
          onResume={() => go(stepHash(wizard.step))}
          onDiscardDraft={() => {
            writeDraft(deviceStorage(), null);
            writePlanId(null);
            touched.current = false;
            dispatch({ type: "restore", state: freshWizard() });
            setDraftExists(false);
          }}
          onOpen={(id) => go(tripHash(id))}
          onNavigate={(id) => void trip.open(id).then(() => go("#/nav"))}
          onDuplicate={(t: TripEntry) => {
            const fresh = freshWizard();
            touched.current = true;
            dispatch({ type: "restore", state: { ...fresh, where: { mode: "districts", district: t.region ?? null, area: null } } });
            go(stepHash("where"));
          }}
          onJoin={(code) => window.location.assign(`${window.location.pathname}?trip=${encodeURIComponent(code)}${IS_MOCK ? "&mock=1" : ""}#/group`)}
          onDemo={() => window.location.assign(`${window.location.pathname}?mock=1#/`)}
          onHow={() => go("#/how")}
          onProfile={() => go("#/more")}
          modeChip={!!features.mode}
          snack={snack}
          onSnackDone={() => setSnack(null)}
          banner={<ModeWarning />}
        />
        <ModeToast />
      </>
    );
  }

  if (route.kind === "wizard") {
    return (
      <Suspense fallback={<Creating />}>
        <Wizard
          state={wizard}
          dispatch={act}
          today={today}
          regions={regionsLoad.data}
          regionsError={regionsLoad.error ? "The list of districts could not be loaded. Check the connection and try again." : null}
          paces={paces}
          nlParse={!!features.nl_parse}
          onStep={(s: StepId) => go(stepHash(s))}
          onBackOut={() => go(LAUNCH_HASH)}
          onClose={closeWizard}
          onFinish={() => {
            go("#/preview");
            void startPlan();
          }}
          planError={planError}
        />
      </Suspense>
    );
  }

  if (route.kind === "preview") {
    if (planning) return <Creating onCancel={() => planning.abort()} />;
    return (
      <Suspense fallback={<Creating />}>
        <Preview
          itinerary={planned?.itinerary ?? null}
          loading={!planned && !planError}
          error={planError}
          summary={wizardSummary(wizard, regionsLoad.data ?? [])}
          onBack={() => go(parentHash(route))}
          onClose={closeWizard}
          onRetry={() => void startPlan()}
          onProceed={(itinerary) => {
            trip.adopt(itinerary, { kind: "solo", facts: { recommender_mode: (planned?.mode || "canned") as "canned", warnings: itinerary.warnings } });
            writeDraft(deviceStorage(), null);
            writePlanId(null);
            setDraftExists(false);
            touched.current = false;
            dispatch({ type: "restore", state: freshWizard() });
            setPlanned(null);
            replaceHash(MAP_HASH);
          }}
        />
      </Suspense>
    );
  }

  if (route.kind === "open") return <Skeleton label="Opening your trip…" cards={2} lines={2} />;

  return (
    <Suspense fallback={<Skeleton label="Opening the map…" cards={2} lines={2} />}>
      <TripHome caps={caps} route={route} />
    </Suspense>
  );
}

/** The map home inside a trip (#/map and its sections, #/nav): the sheet, the dock and navigation. */
function TripHome({ caps, route }: { caps: ReturnType<typeof useCapabilities>; route: AppRoute }) {
  const features = caps.capabilities.features;
  const tabs = visibleTabs(features);
  const online = useOnline();
  const { mode } = useModeContext();
  const { editor, backend } = useTrip();
  const hasTrip = !!editor.itinerary;
  const [snap, setSnap] = useState<Snap>(hasTrip ? "peek" : "half");
  const [tab, navigate] = useSheetSection(tabs, !caps.loading, "itinerary", (id) => setSnap(SECTION_SNAP[id]));
  const [pending, setPending] = useState(0);
  const tripId = editor.itinerary?.itinerary_id ?? null;

  usePoll(
    async () => {
      if (!tripId) return setPending(0);
      setPending((await backend.proposals(tripId)).length);
    },
    PROPOSAL_POLL_MS,
    !!tripId,
    `${tripId}:${editor.itinerary?.version ?? 0}:${tab}`,
  );
  const updateReady = useUpdateAvailable();
  const invited = useRef(tripCodeFromUrl(window.location.search));

  useEffect(() => {
    document.querySelector(".sheet-body")?.scrollTo(0, 0);
  }, [tab]);

  useEffect(() => {
    if (invited.current && features.groups) {
      invited.current = null;
      navigate("group");
    }
  }, [features.groups, navigate]);

  const choose = (id: TabId) => {
    if (id === "plan") go(stepHash("where")); // planning is the wizard now (spec 15)
    else navigate(id);
  };

  return (
    <MapHome
      tabs={tabs}
      section={tab}
      onSection={choose}
      snap={snap}
      onSnap={setSnap}
      online={online}
      simulation={mode === "sim"}
      badges={{ trip: pending > 0 }}
      demo={IS_MOCK}
      features={features}
      startNav={route.kind === "nav"}
      onExit={() => go(LAUNCH_HASH)}
      onNewPlan={() => go(stepHash("where"))}
      controls={
        <>
          <ClockChip />
          {features.mode ? <ModeToggle /> : null}
        </>
      }
      weather={<WeatherChip onOpen={() => choose("trip")} />}
      banner={<ModeWarning />}
    >
      <Suspense fallback={<Skeleton label="Opening…" cards={2} lines={2} />}>
        {tab === "plan" && <PlanScreen features={features} onPlanned={() => { navigate("itinerary"); setSnap("peek"); }} />}
        {tab === "itinerary" && <ItineraryScreen features={features} />}
        {tab === "trip" && <TripScreen features={features} />}
        {tab === "group" && <GroupScreen onPlanned={() => { navigate("itinerary"); setSnap("peek"); }} />}
        {tab === "more" && <MoreScreen capabilities={caps} loading={caps.loading} mock={IS_MOCK} onOpenTrip={() => navigate("itinerary")} />}
      </Suspense>
      {updateReady && !editor.toast ? <UpdateBar onReload={applyUpdate} /> : <Snackbar editor={editor} />}
      <ConflictDialog editor={editor} />
      <ModeToast />
    </MapHome>
  );
}
