// 5.1 Plan: the plain-language box (fills the form, never plans), the form, and the full-screen planning progress.
import { useEffect, useRef, useState, type FormEvent } from "react";
import { PlannerError } from "@shared/api";
import { ApiError } from "@shared/runtimeApi";
import type { FeatureName, NlParseResult, PoiSummary } from "@shared/types";
import { IS_MOCK, currentBackend, plan, runtime } from "../../services";
import { useTrip } from "../../state/TripContext";
import { useAppNow, useAppNowReader, useModeContext } from "../../state/ModeContext";
import { whereAmI } from "../../pwa/whereAmI";
import { datePart, earliestStart } from "@shared/clock";
import { ErrorLine, Spinner } from "../../ui/Feedback";
import { Facts } from "../../ui/Facts";
import { useHome } from "../../home/HomeContext";
import {
  DEFAULT_START,
  DESTINATIONS,
  INTERESTS,
  MAX_DAYS,
  NEAR_KM,
  kmBetween,
  TRAVEL_MODES,
  WEATHER,
  applyParse,
  defaultValues,
  stageAt,
  toRequest,
  validate,
  type FieldName,
  type FormErrors,
  type FormValues,
} from "./planForm";

interface Props {
  features: Record<FeatureName, boolean>;
  onPlanned: () => void;
}

export default function PlanScreen({ features, onPlanned }: Props) {
  const trip = useTrip();
  const readNow = useAppNowReader();
  const { mode, simulator } = useModeContext();
  const nowIso = useAppNow(15000);
  const today = datePart(nowIso);
  const [values, setValues] = useState<FormValues>(() => {
    const now = readNow();
    const e = earliestStart(datePart(now), now);
    return defaultValues(datePart(now), e === "" ? null : e);
  });
  const earliestToday = earliestStart(today, nowIso);
  const earliest = earliestToday === "" ? null : earliestToday;
  const isToday = values.start_date === today;

  // The clock's date moved past the chosen date (Simulation's clock loaded, or midnight passed): follow it.
  useEffect(() => {
    setValues((v) => {
      if (v.start_date >= today) return v;
      const d = defaultValues(today, earliest);
      return { ...v, start_date: d.start_date, daily_start_time: d.daily_start_time, start_now: d.start_now };
    });
  }, [today, earliest]);
  const [errors, setErrors] = useState<FormErrors>({});
  const [attention, setAttention] = useState<FieldName[]>([]);
  const [planError, setPlanError] = useState<string | null>(null);
  const home = useHome();
  const [planning, setPlanning] = useState<{ started: number; controller: AbortController } | null>(null);

  const dateTouched = useRef(false);
  const set = <K extends FieldName>(field: K, value: FormValues[K]) => {
    if (field === "start_date") dateTouched.current = true;
    setValues((v) => {
      // Leaving today: a start time that was "Now" (e.g. 16:00) must not become the start of a later day.
      if (field === "start_date" && value !== today && v.start_date === today && v.start_now) return { ...v, start_date: value as string, daily_start_time: DEFAULT_START };
      return { ...v, [field]: value };
    });
    setAttention((a) => a.filter((f) => f !== field));
    setErrors((e) => ({ ...e, [field]: undefined }));
  };

  const fieldClass = (field: FieldName) => `field${attention.includes(field) ? " needs-attention" : ""}`;

  async function submit(event: FormEvent) {
    event.preventDefault();
    const now = readNow();
    const e = earliestStart(datePart(now), now);
    const slot = e === "" ? null : e;
    // A default date the clock has just moved past (Simulation's clock arriving) follows the clock, like the effect.
    let form = values;
    if (!dateTouched.current && form.start_date < datePart(now)) {
      const d = defaultValues(datePart(now), slot);
      form = { ...form, start_date: d.start_date, daily_start_time: d.daily_start_time, start_now: d.start_now };
      setValues(form);
    }
    const found = validate(form, datePart(now), slot);
    setErrors(found);
    if (Object.values(found).some(Boolean)) return;

    const controller = new AbortController();
    setPlanError(null);
    setPlanning({ started: Date.now(), controller });
    try {
      // Hard rule 0: a trip today starts where the traveller is (GPS in Live, the simulator traveller in Simulation),
      // else at the default start point.
      const position = form.start_date === datePart(now) && !IS_MOCK ? await whereAmI(mode, simulator) : null;
      const centre = DESTINATIONS.find((d) => d.region === form.region)?.center;
      const here = position && centre && kmBetween(position, centre) <= NEAR_KM ? position : null; // far away: the default start
      const response = await plan(toRequest(form, form.start_date === datePart(now) ? slot : null, here ?? undefined), controller.signal) // "Now" only means now on today's date;
      trip.adopt(response.itinerary, { kind: "solo", facts: { recommender_mode: response.recommender_mode, warnings: response.itinerary.warnings } });
      onPlanned();
    } catch (e) {
      if ((e as { name?: string })?.name === "AbortError") setPlanError("Planning was cancelled. Your choices are kept.");
      else setPlanError(e instanceof PlannerError || e instanceof ApiError ? e.message : "Something went wrong while planning. Try again.");
    } finally {
      setPlanning(null);
    }
  }

  return (
    <>
      {/* in the map home the sheet's header already says "Plan a trip": the heading stays for screen readers only */}
      <h1 className={home ? "sr-only" : "screen-title"}>Where to next?</h1>
      {IS_MOCK && (
        <p className="banner" data-testid="demo-note">
          Demo mode: planning shows the Munnar example trip, whatever you choose.
        </p>
      )}

      {features.nl_parse && (
        <PlainLanguageBox
          onFilled={(result) => {
            const applied = applyParse(values, result);
            if (result.preferences.start_date) dateTouched.current = true; // a date the person gave is kept
            setValues(applied.values);
            setAttention(applied.attention);
            setErrors({});
            return applied.notes;
          }}
        />
      )}

      <form className="card stack plan-form" onSubmit={submit} noValidate aria-label="Trip details" data-testid="plan-form">
        <h2 className="form-section">Where and when</h2>
        <div className="field-row">
          <label className={fieldClass("region")}>
            <span>Destination</span>
            <select value={values.region} onChange={(e) => set("region", e.target.value)} data-testid="field-region">
              {DESTINATIONS.map((d) => (
                <option key={d.region} value={d.region}>
                  {d.label}
                </option>
              ))}
            </select>
            <ErrorLine text={errors.region ?? null} />
          </label>
          <label className={fieldClass("start_date")}>
            <span>Start date</span>
            <input type="date" value={values.start_date} min={today} onChange={(e) => set("start_date", e.target.value)} data-testid="field-start-date" />
            <ErrorLine text={errors.start_date ?? null} />
          </label>
        </div>

        <div className="field-row">
          <label className={fieldClass("number_of_days")}>
            <span>Days</span>
            <select value={values.number_of_days} onChange={(e) => set("number_of_days", Number(e.target.value))} data-testid="field-days">
              {Array.from({ length: MAX_DAYS }, (_, i) => i + 1).map((n) => (
                <option key={n} value={n}>
                  {n} {n === 1 ? "day" : "days"}
                </option>
              ))}
            </select>
            <ErrorLine text={errors.number_of_days ?? null} />
          </label>
          <label className={fieldClass("group_size")}>
            <span>People</span>
            <input type="number" inputMode="numeric" min={1} max={30} value={values.group_size} onChange={(e) => set("group_size", Number(e.target.value))} data-testid="field-group-size" />
            <ErrorLine text={errors.group_size ?? null} />
          </label>
        </div>

        <h2 className="form-section">Budget and hours</h2>
        <label className={fieldClass("budget")}>
          <span>Budget for the whole trip ({values.currency === "INR" ? "₹" : values.currency})</span>
          <input type="number" inputMode="numeric" min={1} step={500} value={values.budget} onChange={(e) => set("budget", Number(e.target.value))} data-testid="field-budget" />
          <ErrorLine text={errors.budget ?? null} />
        </label>

        <div className="field-row">
          <div className={fieldClass("daily_start_time")}>
            <label htmlFor="field-start-time">{isToday ? "Leave" : "Day starts"}</label>
            <div className="start-time">
              {isToday && earliest && (
                <button
                  type="button"
                  className="chip"
                  aria-pressed={values.start_now}
                  onClick={() => set("start_now", !values.start_now)}
                  data-testid="start-now"
                >
                  Now
                </button>
              )}
              {!(isToday && values.start_now) && (
                <input
                  id="field-start-time"
                  type="time"
                  step={300}
                  value={values.daily_start_time}
                  min={isToday && earliest ? earliest : undefined}
                  onChange={(e) => set("daily_start_time", e.target.value)}
                  data-testid="field-start-time"
                />
              )}
            </div>
            {isToday && values.start_now && earliest && <span className="small muted">From {earliest}</span>}
            <ErrorLine text={errors.daily_start_time ?? null} />
          </div>
          <label className={fieldClass("daily_end_time")}>
            <span>Day ends</span>
            <input type="time" value={values.daily_end_time} onChange={(e) => set("daily_end_time", e.target.value)} />
            <ErrorLine text={errors.daily_end_time ?? null} />
          </label>
        </div>

        <fieldset className={fieldClass("interests")}>
          <legend>What do you enjoy?</legend>
          <div className="chips" data-testid="field-interests">
            {[...INTERESTS.map((i) => ({ key: i.key, label: i.label })), ...values.interests.filter((k) => !INTERESTS.some((i) => i.key === k)).map((k) => ({ key: k, label: k }))].map((i) => {
              const on = values.interests.includes(i.key);
              return (
                <button
                  key={i.key}
                  type="button"
                  className="chip"
                  aria-pressed={on}
                  onClick={() => set("interests", on ? values.interests.filter((k) => k !== i.key) : [...values.interests, i.key])}
                >
                  {i.label}
                </button>
              );
            })}
          </div>
          <ErrorLine text={errors.interests ?? null} />
        </fieldset>

        {/* Step 2 (spec 5: the plan is a sheet with 1-2 compact steps): everything with a sensible default. */}
        <details className="plan-more" data-testid="plan-more" open={attention.includes("travel_mode") || values.must_visit.length > 0 || undefined}>
          <summary>More options</summary>
          <div className="stack">
        <MustVisit region={values.region} selected={values.must_visit} onChange={(list) => set("must_visit", list)} />

        <div className="field-row">
          <label className={fieldClass("travel_mode")}>
            <span>Getting around</span>
            <select value={values.travel_mode} onChange={(e) => set("travel_mode", e.target.value)}>
              {TRAVEL_MODES.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Weather</span>
            <select value={values.weather_condition} onChange={(e) => set("weather_condition", e.target.value)}>
              {WEATHER.map((w) => (
                <option key={w.value} value={w.value}>
                  {w.label}
                </option>
              ))}
            </select>
          </label>
        </div>

        <label className="switch">
          <span>Step-free places only (wheelchair, elderly)</span>
          <input type="checkbox" checked={values.accessibility_required} onChange={(e) => set("accessibility_required", e.target.checked)} />
        </label>
        <label className="switch">
          <span>Keep a lunch break</span>
          <input type="checkbox" checked={values.include_lunch} onChange={(e) => set("include_lunch", e.target.checked)} />
        </label>
          </div>
        </details>

        <ErrorLine text={planError} testId="plan-error" />
        <div className="plan-submit-bar">
          <Facts
            className="plan-summary tabular"
            data-testid="plan-summary"
            items={[
              `${values.number_of_days} ${values.number_of_days === 1 ? "day" : "days"}`,
              `${values.group_size} ${values.group_size === 1 ? "person" : "people"}`,
              `₹${Number(values.budget || 0).toLocaleString("en-IN")}`,
            ]}
          />
          <button type="submit" className="button button-primary button-block" disabled={planning !== null} data-testid="plan-submit">
            Plan my trip
          </button>
        </div>
      </form>

      {planning && <PlanningProgress started={planning.started} onCancel={() => planning.controller.abort()} />}
    </>
  );
}

function PlainLanguageBox({ onFilled }: { onFilled: (result: NlParseResult) => string[] }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ parsed: NlParseResult; notes: string[] } | null>(null);

  async function fill() {
    setBusy(true);
    setError(null);
    try {
      const parsed = await runtime.nlParse(text);
      const notes = onFilled(parsed);
      setResult({ parsed, notes });
    } catch (e) {
      setResult(null);
      setError(e instanceof ApiError ? e.message : "The sentence could not be read. Fill the form instead.");
    } finally {
      setBusy(false);
    }
  }

  const missingText: Record<string, string> = {
    destination: "where", start_date: "start date", number_of_days: "number of days", budget: "budget", group_size: "how many people",
  };

  return (
    <section className="card stack nl-box" data-testid="nl-box">
      <label className="field">
        <span>Describe your trip in your own words</span>
        <textarea
          value={text}
          maxLength={600}
          placeholder="3 days in Munnar from 19 December, we love tea and waterfalls, budget 20000"
          onChange={(e) => setText(e.target.value)}
          data-testid="nl-text"
        />
      </label>
      <div className="nl-actions">
        <button type="button" className="button button-sage" onClick={() => void fill()} disabled={busy || !text.trim()} data-testid="nl-fill">
          Fill the form
        </button>
        {busy && <Spinner label="Reading…" />}
      </div>
      <ErrorLine text={error} testId="nl-error" />
      {result && (
        <div className="nl-result small" data-testid="nl-result">
          <p className="nl-result-head">
            Form filled. Check it before planning.{" "}
            <span className="badge" data-testid="nl-source">
              {result.parsed.source === "llm" ? "AI" : "Rules"}
            </span>
          </p>
          {result.parsed.missing.length > 0 && (
            <p className="nl-missing" data-testid="nl-missing">
              Still needed: {result.parsed.missing.map((m) => missingText[m] ?? m).join(", ")}.
            </p>
          )}
          {(result.parsed.assumptions.length > 0 || result.notes.length > 0) && (
            <ul className="nl-assumptions" data-testid="nl-assumptions">
              {[...result.notes, ...result.parsed.assumptions].map((a) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}

export function MustVisit({ region, selected, onChange }: { region: string; selected: string[]; onChange: (list: string[]) => void }) {
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<PoiSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const q = query.trim();
    if (q.length < 2) {
      setFound([]);
      return;
    }
    let alive = true;
    const timer = window.setTimeout(() => {
      currentBackend()
        .searchPois(region, q)
        .then((rows) => {
          if (alive) {
            setFound(rows.filter((r) => !selected.includes(r.name)).slice(0, 6));
            setError(null);
          }
        })
        .catch((e: unknown) => alive && setError(e instanceof PlannerError ? e.message : "Search failed."));
    }, 250);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [query, region, selected]);

  return (
    <div className="field">
      <span>Must-see places (optional)</span>
      {selected.length > 0 && (
        <div className="chips" data-testid="must-visit-list">
          {selected.map((name) => (
            <button key={name} type="button" className="chip" aria-pressed="true" aria-label={`Remove ${name}`} onClick={() => onChange(selected.filter((n) => n !== name))}>
              {name} ×
            </button>
          ))}
        </div>
      )}
      <input type="search" value={query} placeholder="Search places, e.g. tea museum" onChange={(e) => setQuery(e.target.value)} data-testid="must-visit-search" />
      <ErrorLine text={error} />
      {found.length > 0 && (
        <ul className="search-results">
          {found.map((p) => (
            <li key={p.poi_id}>
              <button
                type="button"
                className="search-result"
                onClick={() => {
                  onChange([...selected, p.name]);
                  setQuery("");
                }}
              >
                {p.name}
                <span className="muted small"> · {p.category}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Three steps that light up in turn while the planner works (docs/webapp/2_DESIGN.md section 8, Plan). */
const PLANNING_STEPS = ["Choosing places", "Planning the days", "Checking weather and hours"];

function planningStep(seconds: number): number {
  return seconds < 9 ? 0 : seconds < 24 ? 1 : 2;
}

export function PlanningProgress({ started, onCancel }: { started: number; onCancel: () => void }) {
  const [seconds, setSeconds] = useState(0);
  const cancel = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    cancel.current?.focus();
    const timer = window.setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 500);
    return () => window.clearInterval(timer);
  }, [started]);

  const step = planningStep(seconds);
  return (
    <div className="planning" role="dialog" aria-modal="true" aria-labelledby="planning-title" data-testid="planning">
      <div className="planning-inner card card-raised">
        <svg className="planning-route" viewBox="0 0 200 70" aria-hidden="true" focusable="false">
          <path className="planning-route-base" d="M10 55C40 15 70 60 100 34s60-24 90-20" />
          <path className="planning-route-line" d="M10 55C40 15 70 60 100 34s60-24 90-20" pathLength={100} />
          <circle cx="10" cy="55" r="6" className="planning-pin" />
          <circle cx="100" cy="34" r="6" className="planning-pin" />
          <circle cx="190" cy="14" r="6" className="planning-pin planning-pin-end" />
        </svg>
        <h2 id="planning-title" className="planning-title">
          Planning your trip
        </h2>
        <ol className="planning-steps" data-testid="planning-steps">
          {PLANNING_STEPS.map((label, i) => (
            <li key={label} className={i < step ? "is-done" : i === step ? "is-now" : ""} aria-current={i === step ? "step" : undefined}>
              <span className="planning-step-dot" aria-hidden="true" />
              {label}
            </li>
          ))}
        </ol>
        <p className="planning-stage small muted" aria-live="polite" data-testid="planning-stage">
          {stageAt(seconds)}
        </p>
        <p className="muted small tabular">{seconds} s</p>
        <button ref={cancel} type="button" className="button" onClick={onCancel} data-testid="planning-cancel">
          Cancel
        </button>
      </div>
    </div>
  );
}

