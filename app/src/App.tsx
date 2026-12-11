import { Suspense, lazy, useEffect, useRef, useState } from "react";
import { useCapabilities } from "@shared/useCapabilities";
import PlanScreen from "./screens/plan/PlanScreen";
import { Skeleton } from "./ui/Brand";
import { tripCodeFromUrl } from "./screens/group/groupLogic";
// Tabs other than Plan load when first opened, so the map (Leaflet) and drag and drop (dnd-kit) are not in the first
// download (docs/webapp/2_DESIGN.md section 12). The service worker precaches every chunk, so offline still works.
const ItineraryScreen = lazy(() => import("./screens/itinerary/ItineraryScreen"));
const TripScreen = lazy(() => import("./screens/trip/TripScreen"));
const GroupScreen = lazy(() => import("./screens/group/GroupScreen"));
const MoreScreen = lazy(() => import("./screens/more/MoreScreen"));
import { IS_MOCK, runtime } from "./services";
import MapHome from "./home/MapHome";
import { SECTION_SNAP, type Snap } from "./home/sheetLogic";
import Splash from "./shell/Splash";
import { shouldShowSplash, shouldShowWelcome } from "./shell/intro";
import Onboarding from "./screens/welcome/Onboarding";
import Welcome from "./screens/welcome/Welcome";
import { useOnline, useSheetSection } from "./shell/hooks";
import { usePoll } from "./shell/usePoll";
import { PROPOSAL_POLL_MS } from "./screens/trip/tripLogic";
import { ClockChip, ModeToast, ModeToggle, ModeWarning } from "./shell/ModeToggle";
import { WeatherChip } from "./shell/WeatherChip";
import { visibleTabs } from "./shell/routes";
import { ModeProvider, useModeContext } from "./state/ModeContext";
import { TripProvider, useTrip } from "./state/TripContext";
import { applyUpdate, useUpdateAvailable } from "./pwa/register";
import { ConflictDialog, Snackbar, UpdateBar } from "./ui/Feedback";

type IntroPage = "welcome" | "how" | null;

const introOf = (hash: string): IntroPage => (hash === "#/welcome" ? "welcome" : hash === "#/how" ? "how" : null);

/** #/welcome and #/how are full-screen pages outside the tabs; the first visit ever goes to #/welcome. */
function useIntroPage(): [IntroPage, (hash: string) => void] {
  const [page, setPage] = useState<IntroPage>(() => {
    if (shouldShowWelcome(window.location.search, window.location.hash, IS_MOCK)) {
      window.history.replaceState(null, "", "#/welcome");
      return "welcome";
    }
    return introOf(window.location.hash);
  });
  useEffect(() => {
    const onChange = () => setPage(introOf(window.location.hash));
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return [page, (hash) => (window.location.hash = hash)];
}

export default function App() {
  const [splash, setSplash] = useState(() => shouldShowSplash(window.location.search, window.location.hash));
  const [intro, go] = useIntroPage();
  return (
    <TripProvider>
      {intro === "welcome" && <Welcome onPlan={() => go("#/plan")} onHowItWorks={() => go("#/how")} />}
      {intro === "how" && <Onboarding onDone={() => go("#/plan")} />}
      {intro === null && <Screens />}
      {splash && <Splash onDone={() => setSplash(false)} />}
    </TripProvider>
  );
}

function Screens() {
  const caps = useCapabilities(runtime, IS_MOCK);
  return (
    <ModeProvider features={caps.capabilities.features} mock={IS_MOCK}>
      <ScreensWithMode caps={caps} />
    </ModeProvider>
  );
}

function ScreensWithMode({ caps }: { caps: ReturnType<typeof useCapabilities> }) {
  const features = caps.capabilities.features;
  const tabs = visibleTabs(features);
  const online = useOnline();
  const { mode } = useModeContext();
  const { editor, backend } = useTrip();
  const hasTrip = !!editor.itinerary;
  const [snap, setSnap] = useState<Snap>(hasTrip ? "peek" : "half");
  // an old route (#/trip, a link inside a screen) opens its section at its usual height
  const routed = useRef(false);
  const [tab, navigate] = useSheetSection(tabs, !caps.loading, hasTrip ? "itinerary" : "plan", (id) => {
    routed.current = true;
    setSnap(SECTION_SNAP[id]);
  });
  // A saved trip that opens after the first render shows on the map with its summary, unless a route or the user
  // already chose a section (a reload on #/plan stays on Plan; a tab tapped while the trip loads wins).
  const autoOpened = useRef(hasTrip);
  useEffect(() => {
    if (!hasTrip || autoOpened.current) return;
    autoOpened.current = true;
    if (!routed.current && tab === "plan") {
      navigate("itinerary");
      setSnap("peek");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasTrip]);
  const [pending, setPending] = useState(0);
  const tripId = editor.itinerary?.itinerary_id ?? null;

  // The Trip tab gets a small orange dot while a suggested change waits (doc 2 section 4).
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

  // A new section starts at its top, not at the scroll position of the previous one.
  useEffect(() => {
    document.querySelector(".sheet-body")?.scrollTo(0, 0);
  }, [tab]);

  // Opening the app with ?trip=CODE goes to the Group tab once the server says it has groups.
  useEffect(() => {
    if (invited.current && features.groups) {
      invited.current = null;
      navigate("group");
    }
  }, [features.groups, navigate]);

  return (
    <MapHome
      tabs={tabs}
      section={tab}
      onSection={(id) => {
        routed.current = true;
        navigate(id);
      }}
      snap={snap}
      onSnap={setSnap}
      online={online}
      simulation={mode === "sim"}
      badges={{ trip: pending > 0 }}
      demo={IS_MOCK}
      features={features}
      controls={
        <>
          <ClockChip />
          {features.mode ? <ModeToggle /> : null}
        </>
      }
      weather={
        <WeatherChip
          onOpen={() => {
            routed.current = true;
            navigate("trip");
          }}
        />
      }
      banner={<ModeWarning />}
    >
      {tab === "plan" && (
        <PlanScreen
          features={features}
          onPlanned={() => {
            // the route draws on the map and the sheet drops to its summary
            navigate("itinerary");
            setSnap("peek");
          }}
        />
      )}
      <Suspense fallback={<Skeleton label="Opening…" cards={2} lines={2} />}>
      {tab === "itinerary" && <ItineraryScreen features={features} />}
      {tab === "trip" && <TripScreen features={features} />}
      {tab === "group" && (
        <GroupScreen
          onPlanned={() => {
            navigate("itinerary");
            setSnap("peek");
          }}
        />
      )}
      {tab === "more" && (
        <MoreScreen capabilities={caps} loading={caps.loading} mock={IS_MOCK} onOpenTrip={() => navigate("itinerary")} />
      )}
      </Suspense>
      {updateReady && !editor.toast ? <UpdateBar onReload={applyUpdate} /> : <Snackbar editor={editor} />}
      <ConflictDialog editor={editor} />
      <ModeToast />
    </MapHome>
  );
}
