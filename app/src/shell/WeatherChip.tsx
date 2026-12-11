// The weather now, next to the clock on the map: Open-Meteo in Live, the simulator's weather in Simulation, made-up
// hours in the offline demo. The place is the trip's first stop of the day shown (or Munnar town without a trip);
// the hour is the app clock's. Tapping it opens the Trip tab (weather and opening hours for each day).
import { useRef, useState } from "react";
import { datePart } from "@shared/clock";
import { SKY_ICON, SKY_LABEL, hourNow, isWet, skyOfCondition, skyText, type WeatherReply } from "@shared/weatherView";
import { DEFAULT_CENTRE } from "../map/types";
import { useAppNow, useModeContext } from "../state/ModeContext";
import { useTrip } from "../state/TripContext";
import { Icon } from "./icons";
import { usePoll } from "./usePoll";

const REFRESH_MS = 10 * 60 * 1000;
/** After a failed fetch (Open-Meteo busy), try again sooner than the refresh. */
const CHECK_MS = 60 * 1000;

export function WeatherChip({ onOpen }: { onOpen?: () => void }) {
  const { mode } = useModeContext();
  const { backend, editor } = useTrip();
  const now = useAppNow(60000);
  const day = datePart(now);
  const itinerary = editor.itinerary;
  const tripDay = itinerary?.days.find((d) => d.date === day) ?? itinerary?.days[0];
  const first = tripDay?.visits[0];
  const place = first ? { lat: first.lat, lon: first.lon } : DEFAULT_CENTRE;
  const [reply, setReply] = useState<{ key: string; data: WeatherReply } | null>(null);
  const key = `${mode}:${day}:${place.lat.toFixed(2)}:${place.lon.toFixed(2)}`;
  const fetched = useRef<{ key: string; at: number } | null>(null);

  usePoll(
    async () => {
      if (!backend.weatherAt) return;
      const last = fetched.current;
      if (last && last.key === key && Date.now() - last.at < REFRESH_MS) return;
      const data = await backend.weatherAt(place.lat, place.lon, day);
      fetched.current = { key, at: Date.now() };
      setReply({ key, data });
    },
    CHECK_MS,
    !!backend.weatherAt,
    key,
  );

  if (!reply || reply.key !== key) return null;
  const hour = hourNow(reply.data, now);
  if (!hour) return null;
  const sky = skyOfCondition(hour.condition);
  if (sky === "unknown") return null;
  const source = reply.data.provider === "open-meteo" ? "Open-Meteo forecast" : reply.data.provider === "mock" ? "example data" : "simulated";
  const where = first ? `at ${first.name}` : "in Munnar";
  const text = skyText(sky, hour.temp_c);

  return (
    <button
      type="button"
      className={`clock-chip weather-chip${isWet(sky) ? " weather-wet" : ""}`}
      onClick={onOpen}
      title={`${SKY_LABEL[sky]} ${where} now (${source})`}
      aria-label={`Weather ${where}: ${text}`}
      data-testid="weather-chip"
      data-sky={sky}
    >
      <Icon name={SKY_ICON[sky]} size={15} />
      <span>{hour.temp_c === null || hour.temp_c === undefined ? SKY_LABEL[sky] : `${Math.round(hour.temp_c)}°`}</span>
    </button>
  );
}
