// Spoken directions (optional, off by default): the browser's speechSynthesis reads each new instruction and the
// arrival. Quality depends on the device's speech engine. The choice is remembered on this device.
import { useEffect, useRef, useState } from "react";
import type { Navigation } from "./useNavigation";

const KEY = "orbis.nav.voice";

export const voiceSupported = (): boolean => typeof window !== "undefined" && "speechSynthesis" in window;

function say(text: string) {
  if (!voiceSupported()) return;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "en-IN";
  window.speechSynthesis.speak(u);
}

export function useVoice(nav: Navigation): [boolean, () => void] {
  const [on, setOn] = useState(() => {
    try {
      return localStorage.getItem(KEY) === "on";
    } catch {
      return false;
    }
  });
  const spoken = useRef<string | null>(null);

  const step = nav.leg && nav.progress ? nav.leg.steps[nav.progress.next] : undefined;
  const key = step ? `${nav.leg?.to_poi_id}:${nav.progress?.next}` : nav.arrival ? `arrived:${nav.arrival.poiId}` : null;

  useEffect(() => {
    if (!on || !nav.active || !key || key === spoken.current) return;
    spoken.current = key;
    if (step) say(step.instruction);
    else if (nav.arrival) say(`Arrived at ${nav.arrival.name}`);
  }, [on, nav.active, key, step, nav.arrival]);

  useEffect(() => {
    if (!nav.active && voiceSupported()) window.speechSynthesis.cancel();
  }, [nav.active]);

  const toggle = () =>
    setOn((v) => {
      try {
        localStorage.setItem(KEY, v ? "off" : "on");
      } catch {
        /* storage blocked: the choice lasts for this page */
      }
      if (v && voiceSupported()) window.speechSynthesis.cancel();
      return !v;
    });
  return [on, toggle];
}
