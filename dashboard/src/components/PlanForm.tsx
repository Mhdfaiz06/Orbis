import { useId, useState } from "react";

import type { PlanRequest, PoiSummary } from "@shared/types";

// Interest toggle -> recommender interest word and (optional) preferred category.
export const INTERESTS: { key: string; label: string; category?: string }[] = [
  { key: "nature", label: "Nature", category: "nature" },
  { key: "tea", label: "Tea" },
  { key: "heritage", label: "Heritage", category: "historical" },
  { key: "adventure", label: "Adventure", category: "adventure" },
  { key: "wildlife", label: "Wildlife", category: "wildlife" },
  { key: "religious", label: "Religious", category: "religious" },
  { key: "museum", label: "Museum", category: "museum" },
  { key: "viewpoint", label: "Viewpoint", category: "viewpoint" },
];

const DESTINATIONS = [{ value: "munnar", label: "Munnar" }];

function tomorrow(): string {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  return d.toISOString().slice(0, 10);
}

interface Props {
  pois: PoiSummary[];
  busy: boolean;
  onSubmit: (request: PlanRequest) => void;
}

export function PlanForm({ pois, busy, onSubmit }: Props) {
  const id = useId();
  const [region, setRegion] = useState("munnar");
  const [startDate, setStartDate] = useState(tomorrow());
  const [days, setDays] = useState(2);
  const [startTime, setStartTime] = useState("09:00");
  const [endTime, setEndTime] = useState("18:00");
  const [budget, setBudget] = useState(5000);
  const [group, setGroup] = useState(2);
  const [interests, setInterests] = useState<string[]>(["nature", "tea", "viewpoint"]);
  const [mustVisit, setMustVisit] = useState<string[]>([]);
  const [mustDraft, setMustDraft] = useState("");
  const [lunch, setLunch] = useState(true);
  const [problem, setProblem] = useState<string | null>(null);

  const names = new Set(pois.map((p) => p.name));

  function toggle(key: string) {
    setInterests((current) => (current.includes(key) ? current.filter((k) => k !== key) : [...current, key]));
  }

  function addMustVisit() {
    const name = mustDraft.trim();

    if (!name) return;

    if (!names.has(name)) {
      setProblem(`"${name}" is not in the place list. Pick a name from the suggestions.`);
      return;
    }

    setProblem(null);
    setMustVisit((current) => (current.includes(name) ? current : [...current, name]));
    setMustDraft("");
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();

    if (interests.length === 0) {
      setProblem("Choose at least one interest.");
      return;
    }

    if (startTime >= endTime) {
      setProblem("The day has to end after it starts.");
      return;
    }

    setProblem(null);
    const destination = DESTINATIONS.find((d) => d.value === region)?.label ?? region;

    onSubmit({
      region,
      include_lunch: lunch,
      preferences: {
        destination,
        start_date: startDate,
        number_of_days: days,
        budget,
        currency: "INR",
        daily_start_time: startTime,
        daily_end_time: endTime,
        travel_mode: "driving",
        interests,
        preferred_categories: INTERESTS.filter((i) => interests.includes(i.key) && i.category).map(
          (i) => i.category as string,
        ),
        must_visit: mustVisit,
        group_size: group,
        accessibility_required: false,
        weather_condition: "clear",
      },
    });
  }

  return (
    <form className="plan-form" onSubmit={submit} aria-label="Plan a trip">
      <div className="field-row">
        <label className="field">
          <span>Destination</span>
          <select value={region} onChange={(e) => setRegion(e.target.value)}>
            {DESTINATIONS.map((d) => (
              <option key={d.value} value={d.value}>
                {d.label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Start date</span>
          <input type="date" value={startDate} required onChange={(e) => setStartDate(e.target.value)} />
        </label>
      </div>

      <fieldset className="field">
        <legend>Number of days</legend>
        <div className="segmented" role="radiogroup">
          {[1, 2, 3].map((n) => (
            <button
              key={n}
              type="button"
              role="radio"
              aria-checked={days === n}
              className={days === n ? "toggle on" : "toggle"}
              onClick={() => setDays(n)}
            >
              {n}
            </button>
          ))}
        </div>
      </fieldset>

      <div className="field-row">
        <label className="field">
          <span>Day starts</span>
          <input type="time" value={startTime} required onChange={(e) => setStartTime(e.target.value)} />
        </label>
        <label className="field">
          <span>Day ends</span>
          <input type="time" value={endTime} required onChange={(e) => setEndTime(e.target.value)} />
        </label>
      </div>

      <div className="field-row">
        <label className="field">
          <span>Total budget (INR)</span>
          <input
            type="number"
            min={100}
            step={100}
            value={budget}
            required
            onChange={(e) => setBudget(Number(e.target.value))}
          />
        </label>
        <label className="field">
          <span>Group size</span>
          <input type="number" min={1} max={20} value={group} required onChange={(e) => setGroup(Number(e.target.value))} />
        </label>
      </div>

      <fieldset className="field">
        <legend>Interests</legend>
        <div className="toggles">
          {INTERESTS.map((i) => (
            <button
              key={i.key}
              type="button"
              aria-pressed={interests.includes(i.key)}
              className={interests.includes(i.key) ? "toggle on" : "toggle"}
              onClick={() => toggle(i.key)}
            >
              {i.label}
            </button>
          ))}
        </div>
      </fieldset>

      <div className="field">
        <label htmlFor={`${id}-must`}>Must visit (optional)</label>
        <div className="inline">
          <input
            id={`${id}-must`}
            list={`${id}-places`}
            value={mustDraft}
            autoComplete="off"
            onChange={(e) => setMustDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                addMustVisit();
              }
            }}
          />
          <button type="button" className="secondary" onClick={addMustVisit}>
            Add
          </button>
        </div>
        <datalist id={`${id}-places`}>
          {pois.map((p) => (
            <option key={p.poi_id} value={p.name} />
          ))}
        </datalist>
        {mustVisit.length > 0 && (
          <ul className="chosen">
            {mustVisit.map((name) => (
              <li key={name}>
                {name}
                <button
                  type="button"
                  className="remove"
                  aria-label={`Remove ${name}`}
                  onClick={() => setMustVisit((current) => current.filter((n) => n !== name))}
                >
                  Remove
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="field-row">
        <label className="field">
          <span>Travel</span>
          <select value="driving" disabled aria-describedby={`${id}-travel`}>
            <option value="driving">Car</option>
          </select>
          <small id={`${id}-travel`}>Road times use driving routes.</small>
        </label>
        <label className="field check">
          <input type="checkbox" checked={lunch} onChange={(e) => setLunch(e.target.checked)} />
          <span>Include a lunch break</span>
        </label>
      </div>

      {problem && (
        <p className="form-problem" role="alert">
          {problem}
        </p>
      )}

      <button type="submit" className="primary" disabled={busy}>
        {busy ? "Planning" : "Plan trip"}
      </button>
    </form>
  );
}
