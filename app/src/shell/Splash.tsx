// The splash (docs/webapp/2_DESIGN.md 5.1): cream screen, the ring draws itself, the orange dot runs once around it,
// the wordmark and tagline fade in, then the screen lifts away. At most 1.6 s; a tap or any key skips it. With reduced
// motion: the still logo for 600 ms, then a fade.
import { useEffect, useRef, useState } from "react";
import { LogoMark } from "../ui/Brand";
import { markSplashSeen, prefersReducedMotion } from "./intro";

export const SPLASH_MS = 1600;
export const SPLASH_REDUCED_MS = 600;
const LIFT_MS = 300;

export default function Splash({ onDone }: { onDone: () => void }) {
  const [leaving, setLeaving] = useState(false);
  const done = useRef(false);

  useEffect(() => {
    markSplashSeen();
    const finish = () => {
      if (done.current) return;
      done.current = true;
      setLeaving(true);
      window.setTimeout(onDone, LIFT_MS);
    };
    const timer = window.setTimeout(finish, prefersReducedMotion() ? SPLASH_REDUCED_MS : SPLASH_MS - LIFT_MS);
    window.addEventListener("keydown", finish);
    window.addEventListener("pointerdown", finish);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("keydown", finish);
      window.removeEventListener("pointerdown", finish);
    };
  }, [onDone]);

  return (
    <div className={`splash${leaving ? " is-leaving" : ""}`} data-testid="splash" role="presentation">
      <LogoMark size={96} animated />
      <p className="splash-word">Orbis</p>
      <p className="splash-tag">Trips that adapt to the day.</p>
      <span className="sr-only">Orbis is opening. Press any key to skip.</span>
    </div>
  );
}
