// Spec 15 building blocks: the full-screen top bar (Back, title, Close), the labelled stepper, the bottom action bar,
// stepper cards with long-press repeat, the 0-100 intensity slider (drag, track tap, -/+, number, keys), the Mix bar,
// the person-glyph row and the 24-hour day bar with draggable window edges. Sizes and colours from app/design.md.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { INTENSITY_STOPS, mixSentence, type MixPart } from "@shared/interests";
import type { Members, TimeWindow } from "@shared/types";
import { STEP_LABEL, STEPS, type StepId } from "../../logic/appRoutes";
import { barSpan, timeAt } from "../../logic/dayWindows";
import { membersText } from "../../logic/wizard";

const reduced = () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function TopBar({ title, onBack, backLabel, onClose, closeLabel, extra }: { title: string; onBack?: () => void; backLabel: string; onClose?: () => void; closeLabel?: string; extra?: ReactNode }) {
  return (
    <header className="flow-top">
      {onBack ? (
        <button type="button" className="icon-button flow-back" onClick={onBack} aria-label={backLabel} data-testid="flow-back">
          <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true"><path d="M15 5l-7 7 7 7" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" /></svg>
        </button>
      ) : (
        <span className="flow-top-spacer" />
      )}
      <p className="flow-top-title">{title}</p>
      <div className="flow-top-end">
        {extra}
        {onClose && (
          <button type="button" className="icon-button" onClick={onClose} aria-label={closeLabel ?? "Close"} data-testid="flow-close">
            <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" /></svg>
          </button>
        )}
      </div>
    </header>
  );
}

export function Stepper({ current, done, onJump }: { current: StepId; done: StepId[]; onJump: (s: StepId) => void }) {
  return (
    <nav aria-label="Plan steps" className="stepper-wrap">
      <ol className="stepper" data-testid="stepper">
        {STEPS.map((s, i) => {
          const isDone = done.includes(s) && s !== current;
          const state = s === current ? "current" : isDone ? "done" : "todo";
          return (
            <li key={s} className={`stepper-item is-${state}`}>
              <button type="button" className="stepper-button" disabled={!isDone} onClick={() => onJump(s)} aria-current={s === current ? "step" : undefined} data-testid={`step-${s}`}>
                <span className="stepper-dot" aria-hidden="true">{isDone ? "✓" : i + 1}</span>
                <span className="stepper-label">{STEP_LABEL[s]}</span>
                <span className="sr-only">{state === "done" ? " (done)" : state === "todo" ? " (not yet)" : " (current step)"}</span>
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

export function ActionBar({ children, reason }: { children: ReactNode; reason?: string | null }) {
  const [lift, setLift] = useState(0);
  // the bar rides above the on-screen keyboard
  useEffect(() => {
    const vv = window.visualViewport;
    if (!vv) return;
    const on = () => setLift(Math.max(0, window.innerHeight - vv.height - vv.offsetTop));
    vv.addEventListener("resize", on);
    vv.addEventListener("scroll", on);
    return () => {
      vv.removeEventListener("resize", on);
      vv.removeEventListener("scroll", on);
    };
  }, []);
  return (
    <div className="flow-actions" style={lift ? { transform: `translateY(-${lift}px)` } : undefined}>
      {reason ? (
        <p className="flow-reason" role="status" data-testid="next-reason">
          {reason}
        </p>
      ) : null}
      <div className="flow-actions-row">{children}</div>
    </div>
  );
}

/** − count + with long-press repeat; haptic tick where supported (off with reduced motion). */
export function Counter({ label, hint, value, min, max, onChange, icon, testId }: { label: string; hint?: string; value: number; min: number; max: number; onChange: (delta: number) => void; icon?: ReactNode; testId: string }) {
  const timer = useRef<number | null>(null);
  const stop = () => {
    if (timer.current !== null) window.clearInterval(timer.current);
    timer.current = null;
  };
  useEffect(() => stop, []);
  const press = (delta: number) => {
    onChange(delta);
    if (!reduced() && "vibrate" in navigator) navigator.vibrate?.(8);
  };
  const hold = (delta: number) => {
    stop();
    let n = 0;
    timer.current = window.setInterval(() => {
      n += 1;
      if (n > 3) press(delta);
    }, 120);
  };
  return (
    <div className="counter-card" data-testid={testId}>
      <div className="counter-head">
        {icon}
        <div>
          <p className="counter-label" id={`${testId}-label`}>{label}</p>
          {hint && <p className="small muted">{hint}</p>}
        </div>
      </div>
      <div className="counter-row">
        <button type="button" className="step-button" aria-label={`One fewer: ${label}`} disabled={value <= min} onClick={() => press(-1)} onPointerDown={() => hold(-1)} onPointerUp={stop} onPointerLeave={stop} onPointerCancel={stop} data-testid={`${testId}-minus`}>
          −
        </button>
        <output className="counter-value tabular" aria-live="polite" aria-labelledby={`${testId}-label`}>
          {value}
        </output>
        <button type="button" className="step-button" aria-label={`One more: ${label}`} disabled={value >= max} onClick={() => press(1)} onPointerDown={() => hold(1)} onPointerUp={stop} onPointerLeave={stop} onPointerCancel={stop} data-testid={`${testId}-plus`}>
          +
        </button>
      </div>
    </div>
  );
}

/** The person-glyph row: one glyph per traveller (small for children, a cane for elders); above 12 it shows "+N". */
export function PersonRow({ members }: { members: Members }) {
  const glyphs: ("adult" | "elder" | "child" | "infant")[] = [
    ...Array(members.adults).fill("adult"),
    ...Array(members.elders).fill("elder"),
    ...Array(members.children).fill("child"),
    ...Array(members.infants).fill("infant"),
  ];
  const shown = glyphs.slice(0, 12);
  const extra = glyphs.length - shown.length;
  return (
    <div className="person-row" data-testid="person-row">
      <p className="sr-only" aria-live="polite" data-testid="person-text">
        {membersText(members)}
      </p>
      <div className="person-glyphs" aria-hidden="true">
        {shown.map((g, i) => (
          <Glyph key={`${g}-${i}`} kind={g} />
        ))}
        {extra > 0 && <span className="person-more">+{extra}</span>}
      </div>
    </div>
  );
}

function Glyph({ kind }: { kind: "adult" | "elder" | "child" | "infant" }) {
  const scale = kind === "child" ? 0.78 : kind === "infant" ? 0.6 : 1;
  return (
    <svg className={`person-glyph is-${kind}`} viewBox="0 0 24 40" width={24 * scale} height={40 * scale}>
      <circle cx="12" cy="7" r="5" />
      <path d="M5 38V22a7 7 0 0 1 14 0v16" />
      {kind === "elder" && <path className="cane" d="M21 24v14M21 24a3 3 0 0 0-3-3" fill="none" />}
    </svg>
  );
}

export const STEP = 5;
export const PAGE = 20;

/** 0..100 slider (WCAG 2.5.7: tap on the track, −/+, a number field and keys also set it). */
export function IntensitySlider({ label, value, onChange, testId }: { label: string; value: number; onChange: (v: number) => void; testId: string }) {
  const track = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);
  const fromPointer = (clientX: number) => {
    const r = track.current?.getBoundingClientRect();
    if (!r || r.width === 0) return;
    onChange(Math.round(((clientX - r.left) / r.width) * 100 / STEP) * STEP);
  };
  const named = INTENSITY_STOPS.find((s) => s.value === value)?.label;
  const valueText = `${value} percent${named ? `, ${named}` : ""}`;
  const key = (e: React.KeyboardEvent) => {
    const map: Record<string, number> = { ArrowRight: value + STEP, ArrowUp: value + STEP, ArrowLeft: value - STEP, ArrowDown: value - STEP, PageUp: value + PAGE, PageDown: value - PAGE, Home: 0, End: 100 };
    if (!(e.key in map)) return;
    e.preventDefault();
    onChange(Math.max(0, Math.min(100, map[e.key])));
  };
  return (
    <div className="intensity" data-testid={testId}>
      <div className="intensity-head">
        <span className="intensity-label" id={`${testId}-label`}>{label}</span>
        <span className="small muted">{named ?? ""}</span>
      </div>
      <div className="intensity-row">
        <button type="button" className="step-button round-small" aria-label={`Less ${label}`} onClick={() => onChange(Math.max(0, value - STEP))} data-testid={`${testId}-minus`}>
          −
        </button>
        <div
          ref={track}
          className="intensity-track"
          role="slider"
          tabIndex={0}
          aria-labelledby={`${testId}-label`}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={value}
          aria-valuetext={valueText}
          onKeyDown={key}
          onPointerDown={(e) => {
            dragging.current = true;
            (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
            fromPointer(e.clientX);
          }}
          onPointerMove={(e) => dragging.current && fromPointer(e.clientX)}
          onPointerUp={() => (dragging.current = false)}
          onPointerCancel={() => (dragging.current = false)}
          data-testid={`${testId}-track`}
        >
          <span className="intensity-fill" style={{ transform: `scaleX(${value / 100})` }} />
          {INTENSITY_STOPS.map((s) => (
            <span key={s.value} className="intensity-tick" style={{ left: `${s.value}%` }} aria-hidden="true" />
          ))}
          <span className="intensity-thumb" style={{ left: `${value}%` }} aria-hidden="true" />
        </div>
        <button type="button" className="step-button round-small" aria-label={`More ${label}`} onClick={() => onChange(Math.min(100, value + STEP))} data-testid={`${testId}-plus`}>
          +
        </button>
        <input
          className="intensity-number tabular"
          type="number"
          inputMode="numeric"
          min={0}
          max={100}
          step={STEP}
          value={value}
          aria-label={`${label}, percent`}
          onChange={(e) => {
            const n = Number(e.target.value);
            if (Number.isFinite(n)) onChange(Math.max(0, Math.min(100, Math.round(n))));
          }}
          data-testid={`${testId}-number`}
        />
      </div>
      <div className="intensity-stops" aria-hidden="true">
        {INTENSITY_STOPS.map((s) => (
          <span key={s.value}>{s.label}</span>
        ))}
      </div>
    </div>
  );
}

const MIX_TOKENS = ["sage", "teal", "orange", "navy", "sage-deep", "teal-deep", "orange-deep", "navy-soft"];

export function MixBar({ parts, future = true }: { parts: MixPart[]; future?: boolean }) {
  const total = parts.reduce((s, p) => s + p.stops, 0);
  return (
    <div className="mix" data-testid="mix">
      <div className="mix-bar" aria-hidden="true">
        {parts
          .filter((p) => p.stops > 0)
          .map((p, i) => (
            <span key={p.key} className="mix-part" style={{ flexGrow: p.stops, background: `var(--color-${MIX_TOKENS[i % MIX_TOKENS.length]})` }} title={`${p.label}: ${p.stops}`} />
          ))}
        {total === 0 && <span className="mix-part mix-empty" />}
      </div>
      <p className="mix-sentence" data-testid="mix-sentence">
        {mixSentence(parts, future)}
        {parts.some((p) => p.estimated && p.stops > 0) ? " Some interests are matched by place names, so their counts are estimated." : ""}
      </p>
    </div>
  );
}

/** The 05:00-23:00 bar with the day's windows; each window edge can be dragged (the time fields beside it do the
 * same without dragging). */
export function DayBar({ windows, onChange, label }: { windows: TimeWindow[]; onChange: (index: number, w: TimeWindow) => void; label: string }) {
  const bar = useRef<HTMLDivElement>(null);
  const drag = useRef<{ index: number; edge: "start" | "end" } | null>(null);
  const move = (clientX: number) => {
    const d = drag.current;
    const r = bar.current?.getBoundingClientRect();
    if (!d || !r || r.width === 0) return;
    const t = timeAt((clientX - r.left) / r.width);
    const w = windows[d.index];
    onChange(d.index, d.edge === "start" ? { ...w, start: t } : { ...w, end: t });
  };
  return (
    <div className="day-bar" ref={bar} aria-label={label} role="img" onPointerMove={(e) => move(e.clientX)} onPointerUp={() => (drag.current = null)} onPointerCancel={() => (drag.current = null)}>
      {[6, 9, 12, 15, 18, 21].map((h) => (
        <span key={h} className="day-bar-hour" style={{ left: `${((h * 60 - 300) / 1080) * 100}%` }}>
          {h}
        </span>
      ))}
      {windows.map((w, i) => {
        const s = barSpan(w);
        return (
          <span key={i} className="day-bar-window" style={{ left: `${s.left * 100}%`, width: `${s.width * 100}%` }}>
            {(["start", "end"] as const).map((edge) => (
              <span
                key={edge}
                className={`day-bar-handle is-${edge}`}
                onPointerDown={(e) => {
                  e.preventDefault();
                  bar.current?.setPointerCapture(e.pointerId);
                  drag.current = { index: i, edge };
                }}
                aria-hidden="true"
              />
            ))}
          </span>
        );
      })}
    </div>
  );
}

export function Snack({ text, action, onAction, onDone, ms = 10000 }: { text: string; action?: string; onAction?: () => void; onDone: () => void; ms?: number }) {
  useEffect(() => {
    const t = window.setTimeout(onDone, ms);
    return () => window.clearTimeout(t);
  }, [text, ms, onDone]);
  return (
    <div className="flow-snack" role="status" aria-live="polite" data-testid="flow-snack">
      <span>{text}</span>
      {action && onAction && (
        <button type="button" className="flow-snack-action" onClick={onAction} data-testid="flow-snack-action">
          {action}
        </button>
      )}
    </div>
  );
}

/** Moves focus to the screen's heading when the screen (or step) changes (spec 15 section 7). */
export function useFocusHeading(key: string) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    ref.current?.focus({ preventScroll: false });
  }, [key]);
  return ref;
}
