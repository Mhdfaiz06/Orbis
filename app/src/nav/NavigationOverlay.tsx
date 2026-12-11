// Navigation mode UI over the map (docs/webapp/5_MAPS_UX_PROMPT.md): next-maneuver banner (icon, distance, street),
// bottom bar (ETA, remaining distance and time, next stop, End), Recenter after a pan, "Arrived at X" and the dwell
// timer at a stop. Limits are said plainly: the screen must stay on and the app in front.
import { distanceText, maneuverIcon, showThen, type NavLeg } from "@shared/navigation";
import { duration, toMinutes } from "@shared/format";
import { Icon } from "../shell/icons";
import Maneuver from "./Maneuver";
import type { Navigation } from "./useNavigation";

interface Props {
  nav: Navigation;
  /** App clock "HH:MM" (ETA = now + remaining). */
  now: string;
  panned: boolean;
  onRecenter: () => void;
  voice: boolean;
  onVoice: () => void;
  voiceSupported: boolean;
  /** The Reroute button (absent while a reroute card is open). */
  onReroute?: () => void;
  /** Open the route overview (the rest of today, editable). */
  onOverview?: () => void;
  /** Simulation: "voice is off above 10x". */
  voiceNote?: string | null;
  /** Simulation: the clock chip with a quick 1x / 10x / 60x switch. */
  sim?: { speed: number; paused: boolean; setSpeed: (x: number) => void } | null;
}

const SPEEDS = [1, 10, 60];

function addMinutes(hhmm: string, minutes: number): string {
  const m = (toMinutes(hhmm) + Math.round(minutes)) % (24 * 60);
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

export default function NavigationOverlay({ nav, now, panned, onRecenter, voice, onVoice, voiceSupported, onReroute, onOverview, voiceNote, sim }: Props) {
  const { leg, progress, arrival } = nav;
  const step = leg && progress ? leg.steps[progress.next] : undefined;
  const after = leg && progress ? leg.steps[progress.next + 1] : undefined;
  const dwelling = arrival && !leg ? arrival : null;
  const leftMin = dwelling?.leaveAt ? toMinutes(dwelling.leaveAt) - toMinutes(now) : null;

  return (
    <>
      <div className="nav-banner" role="status" aria-live="polite" data-testid="nav-banner">
        {nav.finished && !leg ? (
          <div className="nav-banner-text">
            <strong>All of today’s stops are done.</strong>
            <span>Tap End to leave navigation.</span>
          </div>
        ) : dwelling ? (
          <>
            <Maneuver kind="arrive" />
            <div className="nav-banner-text" data-testid="nav-dwell">
              <strong>At {dwelling.name}</strong>
              <span>{leftMin !== null && dwelling.leaveAt ? (leftMin > 0 ? `Leave at ${dwelling.leaveAt} · ${duration(leftMin)} left` : `Time to leave (planned ${dwelling.leaveAt})`) : "Enjoy the stop"}</span>
            </div>
          </>
        ) : step && progress ? (
          <>
            <Maneuver kind={maneuverIcon(step)} />
            <div className="nav-banner-text">
              <strong className="tabular" data-testid="nav-distance">
                {distanceText(progress.toNext_m)}
              </strong>
              <span data-testid="nav-instruction">{step.instruction}</span>
              {after && after.type !== "arrive" && showThen(nav.leg as NavLeg, progress, realMps(sim)) && (
                <span className="nav-then" data-testid="nav-then">
                  Then {after.instruction.toLowerCase()}
                </span>
              )}
            </div>
          </>
        ) : (
          <div className="nav-banner-text">
            <strong>{nav.error ?? "Finding your position…"}</strong>
          </div>
        )}
      </div>

      {arrival && arrival.at > 0 && (
        <div className="nav-toast" role="status" data-testid="nav-arrived">
          Arrived at {arrival.name}
          {arrival.simAt ? ` · ${arrival.simAt}` : ""}
        </div>
      )}

      {sim && (
        <div className="nav-sim" role="group" aria-label="Simulated clock speed" data-testid="nav-sim">
          <span className="clock-chip clock-sim" data-testid="nav-sim-chip">
            Sim {sim.paused ? "paused" : `${sim.speed}×`}
          </span>
          {SPEEDS.map((x) => (
            <button key={x} type="button" className={`chip${!sim.paused && sim.speed === x ? " is-selected" : ""}`} aria-pressed={!sim.paused && sim.speed === x} onClick={() => sim.setSpeed(x)} data-testid={`nav-speed-${x}`}>
              {x}×
            </button>
          ))}
        </div>
      )}
      {voiceNote && (
        <p className="nav-voice-note small" data-testid="nav-voice-note">
          {voiceNote}
        </p>
      )}

      <div className="nav-side">
        {panned && (
          <button type="button" className="round-button" onClick={onRecenter} aria-label="Recenter on your position" data-testid="nav-recenter">
            <Icon name="recenter" size={22} />
          </button>
        )}
        {onReroute && nav.leg && (
          <button type="button" className="round-button" onClick={onReroute} aria-label="Reroute from here" title="Reroute" data-testid="nav-reroute">
            <Icon name="retry" size={22} />
          </button>
        )}
        {onOverview && (
          <button type="button" className="round-button" onClick={onOverview} aria-label="Route overview: the rest of today" title="Route overview" data-testid="nav-overview">
            <Icon name="pin" size={22} />
          </button>
        )}
        {voiceSupported && (
          <button type="button" className="round-button" onClick={onVoice} aria-pressed={voice} aria-label={voice ? "Turn spoken directions off" : "Turn spoken directions on"} data-testid="nav-voice">
            <Icon name={voice ? "volume" : "mute"} size={22} />
          </button>
        )}
      </div>

      {!dwelling && <div className="nav-bottom" data-testid="nav-bottom">
        <div className="nav-bottom-text">
          {leg && progress ? (
            <>
              <strong className="tabular" data-testid="nav-eta">
                {addMinutes(now, progress.remaining_s / 60)}
              </strong>
              <span className="tabular">
                {distanceText(progress.remaining_m)} · {duration(Math.max(1, Math.round(progress.remaining_s / 60)))}
              </span>
              <span className="nav-next" data-testid="nav-next">
                to {leg.name}
              </span>
            </>
          ) : (
            <span className="nav-next">{dwelling ? `Next: ${nav.finished ? "none" : "routing to the next stop"}` : "Navigation"}</span>
          )}
        </div>
        <button type="button" className="button nav-end" onClick={nav.end} data-testid="nav-end">
          End
        </button>
      </div>}
    </>
  );
}

/** Real metres per second of the car: 50 km/h times the clock speed in Simulation (assumed 50 km/h in Live). */
function realMps(sim: Props["sim"]): number {
  return (50 / 3.6) * (sim && !sim.paused ? sim.speed : 1);
}
