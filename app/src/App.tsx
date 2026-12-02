import { useCapabilities } from "@shared/useCapabilities";
import { GroupScreen, ItineraryScreen, MoreScreen, PlanScreen, TripScreen } from "./screens/Placeholders";
import { IS_MOCK, runtime } from "./services";
import AppShell from "./shell/AppShell";
import { useHashRoute, useMode, useOnline } from "./shell/hooks";
import { modeLabel } from "./shell/modeLabel";
import { visibleTabs } from "./shell/routes";

export default function App() {
  const caps = useCapabilities(runtime, IS_MOCK);
  const features = caps.capabilities.features;
  const tabs = visibleTabs(features);
  const [tab] = useHashRoute(tabs);
  const online = useOnline();
  const mode = useMode(runtime, features.mode);

  return (
    <AppShell tabs={tabs} active={tab} modeLabel={modeLabel(mode, features.mode, IS_MOCK)} online={online}>
      {tab === "plan" && <PlanScreen />}
      {tab === "itinerary" && <ItineraryScreen />}
      {tab === "trip" && <TripScreen />}
      {tab === "group" && <GroupScreen />}
      {tab === "more" && <MoreScreen capabilities={caps} loading={caps.loading} mock={IS_MOCK} />}
    </AppShell>
  );
}
