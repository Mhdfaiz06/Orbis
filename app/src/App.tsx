import { useCapabilities } from "@shared/useCapabilities";
import PlanScreen from "./screens/plan/PlanScreen";
import ItineraryScreen from "./screens/itinerary/ItineraryScreen";
import { GroupScreen, MoreScreen } from "./screens/Placeholders";
import TripScreen from "./screens/trip/TripScreen";
import { IS_MOCK, runtime } from "./services";
import AppShell from "./shell/AppShell";
import { useHashRoute, useMode, useOnline } from "./shell/hooks";
import { modeLabel } from "./shell/modeLabel";
import { visibleTabs } from "./shell/routes";
import { TripProvider, useTrip } from "./state/TripContext";
import { ConflictDialog, Snackbar } from "./ui/Feedback";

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
  const mode = useMode(runtime, features.mode);
  const { editor } = useTrip();

  return (
    <AppShell tabs={tabs} active={tab} modeLabel={modeLabel(mode, features.mode, IS_MOCK)} online={online}>
      {tab === "plan" && <PlanScreen features={features} onPlanned={() => navigate("itinerary")} />}
      {tab === "itinerary" && <ItineraryScreen />}
      {tab === "trip" && <TripScreen features={features} />}
      {tab === "group" && <GroupScreen />}
      {tab === "more" && <MoreScreen capabilities={caps} loading={caps.loading} mock={IS_MOCK} />}
      <Snackbar editor={editor} />
      <ConflictDialog editor={editor} />
    </AppShell>
  );
}
