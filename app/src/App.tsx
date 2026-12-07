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
import { useHashRoute, useMode, useOnline } from "./shell/hooks";
import { modeLabel } from "./shell/modeLabel";
import { visibleTabs } from "./shell/routes";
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
  const features = caps.capabilities.features;
  const tabs = visibleTabs(features);
  const [tab, navigate] = useHashRoute(tabs);
  const online = useOnline();
  const { mode, reload: reloadMode } = useMode(runtime, features.mode);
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
    <AppShell tabs={tabs} active={tab} modeLabel={modeLabel(mode, features.mode, IS_MOCK)} online={online}>
      {tab === "plan" && <PlanScreen features={features} onPlanned={() => navigate("itinerary")} />}
      {tab === "itinerary" && <ItineraryScreen />}
      {tab === "trip" && <TripScreen features={features} />}
      {tab === "group" && <GroupScreen onPlanned={() => navigate("itinerary")} />}
      {tab === "more" && (
        <MoreScreen capabilities={caps} loading={caps.loading} mock={IS_MOCK} mode={mode} onModeChanged={reloadMode} onOpenTrip={() => navigate("itinerary")} />
      )}
      {updateReady && !editor.toast ? <UpdateBar onReload={applyUpdate} /> : <Snackbar editor={editor} />}
      <ConflictDialog editor={editor} />
    </AppShell>
  );
}
