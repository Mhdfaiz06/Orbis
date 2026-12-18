// Draggable bottom sheet over the map (phones): drag the handle or the summary between peek, half and full; a tap on
// the handle steps through them; keyboard: the handle is a button (Enter / Space step, arrows move). From 1024 px the
// sheet is a side panel at full height (CSS) and does not drag.
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { nextSnap, snapAfterDrag, snapHeight, type Snap } from "./sheetLogic";

interface Props {
  snap: Snap;
  onSnap: (s: Snap) => void;
  /** Always visible at the top (the summary in peek). */
  summary: ReactNode;
  children: ReactNode;
  /** Pixels of the map the sheet covers (bottom on phones, left on wide screens), for map padding. */
  onCovered: (covered: { bottom: number; left: number }) => void;
}

const WIDE = "(min-width: 1024px)";

export default function BottomSheet({ snap, onSnap, summary, children, onCovered }: Props) {
  const [vh, setVh] = useState(() => window.innerHeight);
  const [wide, setWide] = useState(() => window.matchMedia(WIDE).matches);
  const [drag, setDrag] = useState<number | null>(null);
  const start = useRef<{ y: number; h: number; t: number; lastY: number; lastT: number; onHandle: boolean } | null>(null);
  const panel = useRef<HTMLElement>(null);

  useEffect(() => {
    const onResize = () => {
      setVh(window.innerHeight);
      setWide(window.matchMedia(WIDE).matches);
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const height = drag ?? snapHeight(snap, vh);

  // A snap change moves the sheet by transform, never by animating its height (app/design.md 7, spring): the height
  // takes its new value at once, the sheet starts where it was and springs to its place. Drags follow the finger.
  const shown = useRef(height);
  useLayoutEffect(() => {
    const el = panel.current;
    const before = shown.current;
    shown.current = height;
    if (!el || wide || drag !== null || before === height) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    el.style.transition = "none";
    el.style.transform = `translateY(${height - before}px)`;
    void el.offsetHeight; // apply the start position before the transition
    el.style.transition = "";
    el.style.transform = "";
  }, [height, wide, drag]);

  useEffect(() => {
    if (wide) onCovered({ bottom: 0, left: panel.current?.offsetWidth ?? 420 });
    else onCovered({ bottom: snapHeight(snap, vh), left: 0 });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [snap, vh, wide]);

  const down = (e: React.PointerEvent) => {
    if (wide) return;
    if ((e.target as HTMLElement).closest("button:not(.sheet-handle), a, input, select, textarea")) return;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    const now = performance.now();
    start.current = { y: e.clientY, h: height, t: now, lastY: e.clientY, lastT: now, onHandle: !!(e.target as HTMLElement).closest(".sheet-handle") };
  };
  const move = (e: React.PointerEvent) => {
    const s = start.current;
    if (!s) return;
    // rubber band (app/design.md 7): past either end the sheet follows at 40 % of the overshoot, then springs back
    const raw = s.h + (s.y - e.clientY);
    const top = snapHeight("full", vh);
    const bottom = snapHeight("peek", vh) * 0.6;
    const h = raw > top ? top + (raw - top) * 0.4 : raw < bottom ? bottom - (bottom - raw) * 0.4 : raw;
    if (Math.abs(e.clientY - s.y) > 4) setDrag(h);
    s.lastY = e.clientY;
    s.lastT = performance.now();
  };
  const up = (e: React.PointerEvent) => {
    const s = start.current;
    start.current = null;
    // with the pointer captured by the grip, the click lands on the grip, not on the handle: a tap on the handle
    // (no drag) steps the sheet here
    if (s && drag === null && s.onHandle && e.type === "pointerup") onSnap(nextSnap(snap));
    if (!s || drag === null) return;
    const dt = Math.max(1, performance.now() - s.t);
    const velocity = (e.clientY - s.y) / dt;
    setDrag(null);
    onSnap(snapAfterDrag(drag, velocity, vh));
  };

  const key = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowUp") onSnap(snap === "peek" ? "half" : "full");
    else if (e.key === "ArrowDown") onSnap(snap === "full" ? "half" : "peek");
    else return;
    e.preventDefault();
  };

  return (
    <section
      ref={panel}
      className={`bottom-sheet snap-${snap}${drag !== null ? " is-dragging" : ""}`}
      style={wide ? undefined : { height }}
      aria-label="Trip panel"
      data-testid="bottom-sheet"
      data-snap={snap}
    >
      <div className="sheet-grip" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
        <button
          type="button"
          className="sheet-handle"
          aria-label={snap === "full" ? "Make the panel smaller" : "Make the panel bigger"}
          onClick={(e) => e.detail === 0 && drag === null && onSnap(nextSnap(snap)) /* keyboard; taps are handled on pointerup */}
          onKeyDown={key}
          data-testid="sheet-handle"
        >
          <span aria-hidden="true" />
        </button>
        {summary}
      </div>
      <div className="sheet-body">{children}</div>
    </section>
  );
}
