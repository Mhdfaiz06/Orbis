import { useEffect, useRef } from "react";
import { useCapabilities } from "@shared/useCapabilities";
import PlanScreen from "./screens/plan/PlanScreen";
import ItineraryScreen from "./screens/itinerary/ItineraryScreen";
import GroupScreen from "./screens/group/GroupScreen";
import { tripCodeFromUrl } from "./screens/group/groupLogic";
import MoreScreen from "./screens/more/MoreScreen";
import TripScreen from "./screens/trip/TripScreen";
import { IS_MOCK, runtime } from "./services";
import AppShell from "./shell/AppShell";
import { useHashRoute, useOnline } from "./shell/hooks";
import { ModeToast, ModeToggle, ModeWarning } from "./shell/ModeToggle";
import { visibleTabs } from "./shell/routes";
import { ModeProvider, useModeContext } from "./state/ModeContext";
import { TripProvider, useTrip } from "./state/TripContext";
import { applyUpdate, useUpdateAvailable } from "./pwa/register";
import { ConflictDialog, Snackbar, UpdateBar } from "./ui/Feedback";

export default function App() {
  return (
    <TripProvider>
      <Screens />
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
  const [tab, navigate] = useHashRoute(tabs);
  const online = useOnline();
  const { mode } = useModeContext();
  const { editor } = useTrip();
  const updateReady = useUpdateAvailable();
  const invited = useRef(tripCodeFromUrl(window.location.search));

  // A new tab starts at its top, not at the scroll position of the previous screen.
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [tab]);

  // Opening the app with ?trip=CODE goes to the Group tab once the server says it has groups.
  useEffect(() => {
    if (invited.current && features.groups) {
      invited.current = null;
      navigate("group");
    }
  }, [features.groups, navigate]);

  return (
    <AppShell
      tabs={tabs}
      active={tab}
      online={online}
      simulation={mode === "sim"}
      demo={IS_MOCK}
      modeControl={features.mode ? <ModeToggle /> : null}
      banner={<ModeWarning />}
    >
      {tab === "plan" && <PlanScreen features={features} onPlanned={() => navigate("itinerary")} />}
      {tab === "itinerary" && <ItineraryScreen />}
      {tab === "trip" && <TripScreen features={features} />}
      {tab === "group" && <GroupScreen onPlanned={() => navigate("itinerary")} />}
      {tab === "more" && (
        <MoreScreen capabilities={caps} loading={caps.loading} mock={IS_MOCK} onOpenTrip={() => navigate("itinerary")} />
      )}
      {updateReady && !editor.toast ? <UpdateBar onReload={applyUpdate} /> : <Snackbar editor={editor} />}
      <ConflictDialog editor={editor} />
      <ModeToast />
    </AppShell>
  );
}
