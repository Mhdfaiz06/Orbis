// Spec 15 section 4: the plan wizard. Six steps, one task each, a labelled stepper, Back that keeps every value,
// Close that saves the draft, and a Next that says why it is disabled. Every input here changes the plan (spec 16
// section 2); inputs without an effect yet are not shown.
import { useMemo, useState, type Dispatch } from "react";
import { allocationMix, INTEREST_BY_KEY, INTERESTS, onlyKeys } from "@shared/interests";
import { capacityEstimate, paceLine } from "@shared/profile";
import type { GroupType, NlParseResult, PaceProfiles, RegionInfo } from "@shared/types";
import { STEP_LABEL, STEP_TITLE, STEPS, stepIndex, type StepId } from "../../logic/appRoutes";
import { PRESETS, presetOf, removeWindow, setWindow, split, totalMinutes, type Preset } from "../../logic/dayWindows";
import { blockReason, dayMinutes, groupSize, MAX_DAYS, MAX_PEOPLE, suggestionsFor, windowsForDay, type WizardAction, type WizardState } from "../../logic/wizard";
import { runtime } from "../../services";
import { MustVisit } from "../plan/PlanScreen";
import { CategoryIcon } from "../../ui/CategoryIcon";
import { TRAVEL_MODES } from "../plan/planForm";
import { ActionBar, Counter, DayBar, IntensitySlider, MixBar, PersonRow, Snack, Stepper, TopBar, useFocusHeading } from "./widgets";

interface Props {
  state: WizardState;
  dispatch: Dispatch<WizardAction>;
  today: string;
  regions: RegionInfo[] | null;
  regionsError: string | null;
  paces: PaceProfiles;
  nlParse: boolean;
  onStep: (step: StepId) => void;
  onBackOut: () => void;
  onClose: () => void;
  onFinish: () => void;
  planError: string | null;
}

export default function Wizard(p: Props) {
  const { state: s, dispatch } = p;
  const step = s.step;
  const i = stepIndex(step);
  const reason = blockReason(s, step, p.today, p.regions ?? []);
  const heading = useFocusHeading(step);
  const last = i === STEPS.length - 1;

  const back = () => (i === 0 ? p.onBackOut() : p.onStep(STEPS[i - 1]));
  const next = () => {
    if (reason) return;
    dispatch({ type: "next" });
    if (last) p.onFinish();
    else p.onStep(STEPS[i + 1]);
  };

  return (
    <div className="flow wizard" data-testid="wizard" data-step={step}>
      <TopBar
        title={STEP_LABEL[step]}
        onBack={back}
        backLabel={i === 0 ? "Back to home" : `Back to ${STEP_TITLE[STEPS[i - 1]].replace(/\?$/, "")}`}
        onClose={p.onClose}
        closeLabel="Close the plan and save a draft"
      />
      <Stepper current={step} done={s.done} onJump={p.onStep} />
      <main className="flow-body step-body" key={step}>
        <h1 className="flow-title" tabIndex={-1} ref={heading}>
          {STEP_TITLE[step]}
        </h1>
        {step === "where" && <WhereStep {...p} />}
        {step === "who" && <WhoStep {...p} />}
        {step === "days" && <DaysStep {...p} />}
        {step === "interests" && <InterestsStep {...p} />}
        {step === "pace" && <PaceStep {...p} />}
        {step === "extras" && <ExtrasStep {...p} />}
        {last && p.planError && (
          <p className="banner banner-warn" role="alert" data-testid="plan-error">
            {p.planError} Your choices are kept.
          </p>
        )}
      </main>
      <ActionBar reason={reason}>
        <button type="button" className="button button-quiet" onClick={back} data-testid="wizard-back">
          Back
        </button>
        <button type="button" className="button button-primary flow-primary" onClick={next} disabled={!!reason} aria-describedby={reason ? "next-reason" : undefined} data-testid="wizard-next">
          {last ? "See my plan" : "Next"}
        </button>
      </ActionBar>
    </div>
  );
}

// ---------- 1. Where ----------

function WhereStep({ state: s, dispatch, regions, regionsError }: Props) {
  const [query, setQuery] = useState("");
  const list = regions ?? [];
  const districts = list.filter((r) => r.kind === "district");
  const areas = list.filter((r) => r.kind === "area");
  const q = query.trim().toLowerCase();
  const matches = q.length >= 2 ? list.filter((r) => r.label.toLowerCase().includes(q)) : [];
  const chosen = s.where.area ?? s.where.district;
  const pick = (r: RegionInfo) =>
    dispatch({ type: "patch", patch: { where: { mode: "districts", district: r.kind === "district" ? r.key : r.district, area: r.kind === "area" ? r.key : null } } });
  const status = (r: RegionInfo) => (r.data_status === "ready" ? `${r.place_count} places` : r.data_status === "limited" ? `Limited data · ${r.place_count} places` : "Coming soon");
  const selected = list.find((r) => r.key === chosen);

  return (
    <>
      <div className="choice-cards">
        <button type="button" className="choice-card" aria-pressed={s.where.mode === "kerala"} onClick={() => dispatch({ type: "patch", patch: { where: { ...s.where, mode: "kerala" } } })} data-testid="where-kerala">
          <span className="choice-title">Whole Kerala</span>
          <span className="small muted">All 14 districts</span>
        </button>
        <button type="button" className="choice-card" aria-pressed={s.where.mode === "districts"} onClick={() => dispatch({ type: "patch", patch: { where: { ...s.where, mode: "districts" } } })} data-testid="where-districts">
          <span className="choice-title">Choose a district</span>
          <span className="small muted">Or a town like Munnar</span>
        </button>
      </div>
      {s.where.mode === "kerala" && (
        <p className="note" data-testid="kerala-note">
          A trip covers one district for now. Pick where to start below, then plan the next district as a second trip.
        </p>
      )}
      <div className="field">
        <label className="field-label" htmlFor="where-search">
          Find a district or a place
        </label>
        <input id="where-search" className="input" type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Munnar, Kochi, Wayanad…" autoComplete="off" data-testid="where-search" />
        {matches.length > 0 && (
          <ul className="search-results">
            {matches.map((r) => (
              <li key={r.key}>
                <button
                  type="button"
                  className="search-result"
                  disabled={r.place_count === 0}
                  onClick={() => {
                    pick(r);
                    setQuery("");
                  }}
                >
                  {r.label}
                  <span className="muted small"> · {r.kind === "area" ? `in ${list.find((d) => d.key === r.district)?.label ?? r.district}` : "district"} · {status(r)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      {regionsError && (
        <p className="banner banner-warn" role="alert">
          {regionsError}
        </p>
      )}
      {!regions && !regionsError && <div className="skeleton-chips" aria-label="Loading districts" />}
      {areas.length > 0 && (
        <section>
          <h2 className="flow-h2">Places with the most data</h2>
          <div className="chips" role="group" aria-label="Places">
            {areas.map((r) => (
              <button key={r.key} type="button" className="chip" aria-pressed={chosen === r.key} disabled={r.place_count === 0} onClick={() => pick(r)} data-testid={`region-${r.key}`}>
                {r.label} <span className="chip-note">{status(r)}</span>
              </button>
            ))}
          </div>
        </section>
      )}
      {districts.length > 0 && (
        <section>
          <h2 className="flow-h2">Districts</h2>
          <div className="chips" role="group" aria-label="Districts">
            {districts.map((r) => (
              <button key={r.key} type="button" className="chip" aria-pressed={chosen === r.key} disabled={r.place_count === 0} onClick={() => pick(r)} data-testid={`region-${r.key}`}>
                {r.label} <span className="chip-note">{status(r)}</span>
              </button>
            ))}
          </div>
        </section>
      )}
      <p className="small muted" data-testid="where-summary">
        {selected ? `${selected.label}: ${selected.place_count} places from OpenStreetMap${selected.data_status === "limited" ? " (limited data)" : ""}. One district per trip for now.` : "Nothing chosen yet."}
      </p>
    </>
  );
}

// ---------- 2. Who ----------

const GROUP_TYPES: { key: GroupType; label: string }[] = [
  { key: "solo", label: "Solo" },
  { key: "couple", label: "Couple" },
  { key: "family", label: "Family" },
  { key: "friends", label: "Friends" },
  { key: "seniors", label: "Seniors" },
  { key: "colleagues", label: "Colleagues" },
];

function WhoStep({ state: s, dispatch }: Props) {
  const size = groupSize(s.members);
  const suggestions = suggestionsFor(s);
  return (
    <>
      <PersonRow members={s.members} />
      <div className="counter-grid">
        <Counter label="Adults" value={s.members.adults} min={1} max={MAX_PEOPLE} onChange={(d) => dispatch({ type: "member", who: "adults", delta: d })} testId="count-adults" />
        <Counter label="Elders" hint="60 and over" value={s.members.elders} min={0} max={MAX_PEOPLE} onChange={(d) => dispatch({ type: "member", who: "elders", delta: d })} testId="count-elders" />
        <Counter label="Children" hint="5 to 12" value={s.members.children} min={0} max={MAX_PEOPLE} onChange={(d) => dispatch({ type: "member", who: "children", delta: d })} testId="count-children" />
        <Counter label="Infants" hint="Under 5" value={s.members.infants} min={0} max={MAX_PEOPLE} onChange={(d) => dispatch({ type: "member", who: "infants", delta: d })} testId="count-infants" />
      </div>
      <p className="small muted" data-testid="group-size">
        {size} {size === 1 ? "person" : "people"}. Entry costs are counted for everyone; with elders or children the drives are kept shorter and there is a short rest after each.
      </p>
      <section>
        <h2 className="flow-h2">What kind of group?</h2>
        <div className="chips" role="group" aria-label="Group type">
          {GROUP_TYPES.map((g) => (
            <button key={g.key} type="button" className="chip" aria-pressed={s.group_type === g.key} onClick={() => dispatch({ type: "patch", patch: { group_type: s.group_type === g.key ? null : g.key } })} data-testid={`group-${g.key}`}>
              {g.label}
            </button>
          ))}
        </div>
        {suggestions.length > 0 && (
          <div className="suggestions" data-testid="suggestions">
            <p className="small muted">Suggested for this group. Tap to use:</p>
            <div className="chips">
              {suggestions.map((x) => (
                <button key={x.label} type="button" className="chip chip-suggested" onClick={() => dispatch({ type: "patch", patch: x.patch })} data-testid={`suggest-${x.label}`}>
                  + {x.label}
                </button>
              ))}
            </div>
          </div>
        )}
      </section>
      <label className="toggle-card">
        <input type="checkbox" checked={s.step_free} onChange={(e) => dispatch({ type: "patch", patch: { step_free: e.target.checked } })} data-testid="step-free" />
        <span>
          <span className="choice-title">Needs step-free access</span>
          <span className="small muted">Leaves out places marked as not step-free</span>
        </span>
      </label>
    </>
  );
}

// ---------- 3. Days ----------

function DaysStep({ state: s, dispatch, paces }: Props) {
  const [removed, setRemoved] = useState<{ day: number; windows: typeof s.windows[0] } | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const dayCount = s.same_every_day ? 1 : s.days;
  const change = (day: number, windows: typeof s.windows[0]) => dispatch({ type: "windows", day, windows });
  return (
    <>
      <div className="field-row">
        <div className="field">
          <label className="field-label" htmlFor="start-date">
            Start date
          </label>
          <input id="start-date" className="input" type="date" value={s.start_date} onChange={(e) => dispatch({ type: "patch", patch: { start_date: e.target.value } })} data-testid="start-date" />
        </div>
        <Counter label="Days" value={s.days} min={1} max={MAX_DAYS} onChange={(d) => dispatch({ type: "days", days: s.days + d })} testId="count-days" />
      </div>
      <p className="small muted">Up to {MAX_DAYS} days per trip.</p>
      <label className="switch-row">
        <input type="checkbox" role="switch" checked={s.same_every_day} onChange={(e) => dispatch({ type: "patch", patch: { same_every_day: e.target.checked, windows: e.target.checked ? [s.windows[0]] : Array.from({ length: s.days }, (_, k) => s.windows[k] ?? s.windows[0]) } })} data-testid="same-every-day" />
        <span>Same hours every day</span>
      </label>
      {note && (
        <p className="small note" role="status">
          {note}
        </p>
      )}
      {Array.from({ length: dayCount }, (_, day) => {
        const ws = windowsForDay(s, day);
        const preset = presetOf(ws);
        const stops = capacityEstimate(totalMinutes(ws), s.pace, paces);
        return (
          <section key={day} className="day-card" data-testid={`day-card-${day}`}>
            <h2 className="flow-h2">{s.same_every_day ? "Every day" : `Day ${day + 1}`}</h2>
            <DayBar
              windows={ws}
              label={`Available ${ws.map((w) => `${w.start} to ${w.end}`).join(" and ")}`}
              onChange={(index, w) => {
                const r = setWindow(ws, index, w);
                setNote(r.note);
                change(day, r.windows);
              }}
            />
            <div className="chips" role="group" aria-label="Presets">
              {(Object.keys(PRESETS) as Preset[]).map((k) => (
                <button key={k} type="button" className="chip" aria-pressed={preset === k} onClick={() => change(day, PRESETS[k].windows)} data-testid={`preset-${k}-${day}`}>
                  {PRESETS[k].label}
                </button>
              ))}
              <span className={`chip chip-static${preset === "custom" ? " is-on" : ""}`}>Custom</span>
            </div>
            <ul className="window-list">
              {ws.map((w, index) => (
                <li key={index} className="window-row" data-testid={`window-${day}-${index}`}>
                  <label className="sr-only" htmlFor={`w-${day}-${index}-a`}>
                    Window {index + 1} starts
                  </label>
                  <input id={`w-${day}-${index}-a`} className="input input-time" type="time" step={300} value={w.start} onChange={(e) => {
                    const r = setWindow(ws, index, { ...w, start: e.target.value });
                    setNote(r.note);
                    change(day, r.windows);
                  }} data-testid={`window-start-${day}-${index}`} />
                  <span aria-hidden="true">to</span>
                  <label className="sr-only" htmlFor={`w-${day}-${index}-b`}>
                    Window {index + 1} ends
                  </label>
                  <input id={`w-${day}-${index}-b`} className="input input-time" type="time" step={300} value={w.end} onChange={(e) => {
                    const r = setWindow(ws, index, { ...w, end: e.target.value });
                    setNote(r.note);
                    change(day, r.windows);
                  }} data-testid={`window-end-${day}-${index}`} />
                  {ws.length > 1 && (
                    <button type="button" className="icon-button" aria-label={`Remove the ${w.start} to ${w.end} window`} onClick={() => {
                      setRemoved({ day, windows: ws });
                      change(day, removeWindow(ws, index));
                    }} data-testid={`window-remove-${day}-${index}`}>
                      ✕
                    </button>
                  )}
                </li>
              ))}
            </ul>
            <div className="day-card-actions">
              <button type="button" className="button button-quiet" disabled={!split(ws)} onClick={() => {
                const out = split(ws);
                if (out) change(day, out);
              }} data-testid={`split-${day}`}>
                Add a break
              </button>
              {!s.same_every_day && day === 0 && s.days > 1 && (
                <button type="button" className="link-button" onClick={() => dispatch({ type: "copyToAll" })} data-testid="copy-to-all">
                  Copy to all days
                </button>
              )}
            </div>
            <p className="small capacity" data-testid={`capacity-${day}`}>
              About {stops} {stops === 1 ? "stop fits" : "stops fit"} in {Math.round((dayMinutes(s, day) / 60) * 10) / 10} hours at a {s.pace} pace.
            </p>
          </section>
        );
      })}
      {removed && (
        <Snack
          text="Window removed."
          action="Undo"
          onAction={() => {
            change(removed.day, removed.windows);
            setRemoved(null);
          }}
          onDone={() => setRemoved(null)}
        />
      )}
    </>
  );
}

// ---------- 4. Interests ----------

function InterestsStep({ state: s, dispatch, regions, paces }: Props) {
  const selected = Object.keys(s.interests);
  const offered = INTERESTS.filter((x) => x.available);
  // the stops the trip is expected to have: the calibrated capacity of each day's hours at this pace
  const n = Math.max(1, Array.from({ length: s.days }, (_, d) => capacityEstimate(dayMinutes(s, d), s.pace, paces)).reduce((a, b) => a + b, 0));
  const mix = useMemo(() => allocationMix(s.interests, n), [s.interests, n]);
  const only = onlyKeys(s.interests);
  const region = s.where.area ?? s.where.district ?? "munnar";
  const ready = (regions ?? []).find((r) => r.key === region);
  return (
    <>
      <div className="interest-grid" role="group" aria-label="Interests">
        {offered.map((x) => (
          <button
            key={x.key}
            type="button"
            className="interest-card"
            aria-pressed={x.key in s.interests}
            onClick={() => dispatch({ type: "interest", key: x.key, weight: x.key in s.interests ? 0 : 50 })}
            data-testid={`interest-${x.key}`}
          >
            <span className="interest-icon" aria-hidden="true">
              <CategoryIcon category={ICON_CATEGORY[x.key] ?? "nature"} size={22} />
            </span>
            <span>{x.label}</span>
            {x.estimated && <span className="chip-note">by name</span>}
          </button>
        ))}
      </div>
      {selected.length > 0 && (
        <section className="intensity-list" aria-label="How much of each">
          <div className="intensity-list-head">
            <h2 className="flow-h2">How much of each?</h2>
            <button type="button" className="link-button" onClick={() => dispatch({ type: "balance" })} data-testid="balance">
              Balanced
            </button>
          </div>
          {selected.map((k) => (
            <IntensitySlider key={k} label={INTEREST_BY_KEY[k]?.label ?? k} value={s.interests[k]} onChange={(v) => dispatch({ type: "interest", key: k, weight: v })} testId={`slider-${k}`} />
          ))}
          <MixBar parts={mix} />
          <ul className="rules small muted">
            <li>0 turns an interest off. In between, the numbers are shares of the plan.</li>
            <li>100 means only this: other places are left out, except the ones you name below.</li>
            {only.length > 0 && <li data-testid="only-note">Only {only.map((k) => INTEREST_BY_KEY[k]?.label.toLowerCase() ?? k).join(" and ")} will be planned.</li>}
          </ul>
        </section>
      )}
      <MustVisit region={region} selected={s.must_visit} onChange={(list) => dispatch({ type: "patch", patch: { must_visit: list } })} />
      {ready && ready.data_status !== "ready" && <p className="small note">{ready.label} has limited data, so some interests may find few places.</p>}
    </>
  );
}

/** The category drawing that stands for each interest (ui/CategoryIcon.tsx line icons). */
const ICON_CATEGORY: Record<string, string> = {
  nature: "nature", tea: "leisure", viewpoints: "viewpoint", waterfalls: "beach", historic: "historical", devotional: "religious",
  wildlife: "wildlife", adventure: "adventure", beaches: "beach", backwaters: "beach", museums: "museum", food_markets: "shopping", spices: "shopping",
};

// ---------- 5. Pace and crowds ----------

const PACE_TEXT: Record<string, { title: string; text: string }> = {
  fast: { title: "Fast", text: "Most places, least time at each. Good if you want to see a lot." },
  moderate: { title: "Moderate", text: "A balanced mix of places and time." },
  relaxed: { title: "Relaxed", text: "Fewer places, more time at each. Good for families and slow travel." },
};

function PaceStep({ state: s, dispatch, paces }: Props) {
  return (
    <>
      <div className="pace-cards" role="radiogroup" aria-label="Pace">
        {paces.paces.map((p) => {
          const line = paceLine(p);
          return (
            <button key={p.key} type="button" role="radio" aria-checked={s.pace === p.key} className="choice-card pace-card" onClick={() => dispatch({ type: "patch", patch: { pace: p.key } })} data-testid={`pace-${p.key}`}>
              <PaceArt pace={p.key} />
              <span className="choice-title">{PACE_TEXT[p.key].title}</span>
              <span className="small">{PACE_TEXT[p.key].text}</span>
              <span className="small muted tabular" data-testid={`pace-line-${p.key}`}>
                {line ?? `Up to ${p.max_stops_per_day} stops a day`}
              </span>
            </button>
          );
        })}
      </div>
      <section>
        <h2 className="flow-h2">Crowds</h2>
        <div className="radio-list" role="radiogroup" aria-label="Crowds">
          {[
            { key: "avoid", label: "Avoid crowded places", note: "Left out unless you named them" },
            { key: "quiet_times", label: "Include them, visit at quiet times", note: "The default" },
            { key: "ignore", label: "Don't mind crowds", note: "Times are not moved for crowds" },
          ].map((c) => (
            <label key={c.key} className="radio-row">
              <input type="radio" name="crowds" checked={s.crowd_policy === c.key} onChange={() => dispatch({ type: "patch", patch: { crowd_policy: c.key as WizardState["crowd_policy"] } })} data-testid={`crowd-${c.key}`} />
              <span>
                {c.label}
                <span className="small muted block">{c.note}</span>
              </span>
            </label>
          ))}
        </div>
        <p className="small muted">Crowded places are visited at the quietest time that day when we have the data. Most crowd data is estimated from the kind of place, and the plan says so.</p>
      </section>
    </>
  );
}

function PaceArt({ pace }: { pace: string }) {
  const dots = pace === "fast" ? 6 : pace === "moderate" ? 4 : 2;
  return (
    <svg className="pace-art" viewBox="0 0 120 24" aria-hidden="true">
      <path d="M6 12 H114" />
      {Array.from({ length: dots }, (_, k) => (
        <circle key={k} cx={6 + (k * 108) / Math.max(1, dots - 1)} cy="12" r={pace === "relaxed" ? 7 : pace === "moderate" ? 5 : 4} />
      ))}
    </svg>
  );
}

// ---------- 6. Extras ----------

function ExtrasStep({ state: s, dispatch, nlParse }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const size = groupSize(s.members);
  const total = s.budget_per_person ? s.budget * size : s.budget;

  async function understand() {
    setBusy(true);
    setError(null);
    try {
      const r: NlParseResult = await runtime.nlParse(s.free_text);
      dispatch({ type: "patch", patch: { ...applyParsed(s, r), parsed: chipsOf(r) } });
    } catch {
      setError("That could not be read. The choices above still count.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="field">
        <label className="field-label" htmlFor="budget">
          Budget for entry tickets (₹)
        </label>
        <div className="budget-row">
          <input id="budget" className="budget-range" type="range" min={500} max={50000} step={500} value={s.budget} onChange={(e) => dispatch({ type: "patch", patch: { budget: Number(e.target.value) } })} aria-valuetext={`${s.budget} rupees`} />
          <input className="input input-number tabular" type="number" inputMode="numeric" min={0} step={100} value={s.budget} aria-label="Budget in rupees" onChange={(e) => dispatch({ type: "patch", patch: { budget: Math.max(0, Number(e.target.value) || 0) } })} data-testid="budget" />
        </div>
        <div className="chips" role="group" aria-label="Budget is">
          <button type="button" className="chip" aria-pressed={!s.budget_per_person} onClick={() => dispatch({ type: "patch", patch: { budget_per_person: false } })}>
            Total
          </button>
          <button type="button" className="chip" aria-pressed={s.budget_per_person} onClick={() => dispatch({ type: "patch", patch: { budget_per_person: true } })} data-testid="budget-per-person">
            Per person
          </button>
        </div>
        <p className="small muted tabular">₹{total.toLocaleString("en-IN")} for the group of {size}.</p>
      </div>
      <div className="field">
        <label className="field-label" htmlFor="travel-mode">
          Getting around
        </label>
        <select id="travel-mode" className="input" value={s.travel_mode} onChange={(e) => dispatch({ type: "patch", patch: { travel_mode: e.target.value } })}>
          {TRAVEL_MODES.map((m) => (
            <option key={m.value} value={m.value}>
              {m.label}
            </option>
          ))}
        </select>
      </div>
      <label className="switch-row">
        <input type="checkbox" role="switch" checked={s.include_lunch} onChange={(e) => dispatch({ type: "patch", patch: { include_lunch: e.target.checked } })} />
        <span>Keep an hour for lunch (inside your hours)</span>
      </label>
      <label className="switch-row">
        <input type="checkbox" role="switch" checked={s.weather === "rain"} onChange={(e) => dispatch({ type: "patch", patch: { weather: e.target.checked ? "rain" : "clear" } })} />
        <span>Expect rain: prefer indoor places</span>
      </label>
      <p className="small muted">Step-free access: {s.step_free ? "yes" : "no"} (set under Who).</p>
      <p className="small muted">Each day starts from the town centre of the place you chose.</p>
      {nlParse && (
        <div className="field">
          <label className="field-label" htmlFor="free-text">
            Anything else?
          </label>
          <textarea id="free-text" className="input" rows={3} value={s.free_text} onChange={(e) => dispatch({ type: "patch", patch: { free_text: e.target.value } })} placeholder="e.g. we love tea gardens and want to see Eravikulam" data-testid="free-text" />
          <button type="button" className="button button-quiet" onClick={() => void understand()} disabled={busy || !s.free_text.trim()} data-testid="free-text-read">
            {busy ? "Reading…" : "Use this"}
          </button>
          {error && <p className="small danger-text">{error}</p>}
          {s.parsed.length > 0 && (
            <div className="chips" data-testid="parsed-chips">
              {s.parsed.map((c) => (
                <button key={`${c.field}:${c.label}`} type="button" className="chip" aria-pressed="true" aria-label={`Remove ${c.label}`} onClick={() => dispatch({ type: "patch", patch: { parsed: s.parsed.filter((x) => x !== c), ...(c.field === "must_visit" ? { must_visit: s.must_visit.filter((m) => m !== c.label) } : {}) } })}>
                  {c.label} ×
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </>
  );
}

/** Fields of the parse that this wizard has: must-visit places, days, budget, group size, interests. */
function applyParsed(s: WizardState, r: NlParseResult): Partial<WizardState> {
  const p = r.preferences;
  const out: Partial<WizardState> = {};
  if (p.must_visit?.length) out.must_visit = [...new Set([...s.must_visit, ...p.must_visit])];
  if (p.number_of_days) out.days = Math.min(MAX_DAYS, Math.max(1, p.number_of_days));
  if (p.budget) out.budget = p.budget;
  if (p.interests?.length) {
    const map: Record<string, string> = { viewpoint: "viewpoints", heritage: "historic", religious: "devotional", museum: "museums" };
    const add = Object.fromEntries(p.interests.map((i) => [map[i] ?? i, 50]).filter(([k]) => INTEREST_BY_KEY[k as string]));
    out.interests = { ...s.interests, ...add };
  }
  return out;
}

function chipsOf(r: NlParseResult): { field: string; label: string }[] {
  const p = r.preferences;
  return [
    ...(p.must_visit ?? []).map((m) => ({ field: "must_visit", label: m })),
    ...(p.number_of_days ? [{ field: "days", label: `${p.number_of_days} days` }] : []),
    ...(p.budget ? [{ field: "budget", label: `₹${p.budget}` }] : []),
    ...(p.interests ?? []).map((i) => ({ field: "interests", label: i })),
  ];
}
