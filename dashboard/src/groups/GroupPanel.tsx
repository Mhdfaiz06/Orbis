// "Plan with friends" (F4): create or join a trip, set your preferences, plan for the whole group.
import { createContext, useContext, useEffect, useId, useState } from "react";

import { PlannerError } from "@shared/api";
import { INTERESTS } from "../components/PlanForm";
import type { PoiSummary } from "@shared/types";
import {
  groupApi,
  inviteLink,
  saveMembership,
  type GroupPlanResponse,
  type MemberPrefs,
  type Membership,
  type Pace,
  type TripView,
} from "@shared/groups";

const PACES: { key: Pace; label: string }[] = [
  { key: "relaxed", label: "Relaxed" },
  { key: "balanced", label: "Balanced" },
  { key: "packed", label: "Packed" },
];

/** poi_id -> names of the members the stop fits ("Fits Anna, Ravi" on the stop card). */
export const FitsContext = createContext<Record<string, string[]> | null>(null);

export function useFits(poiId: string): string[] {
  return useContext(FitsContext)?.[poiId] ?? [];
}

export function fitsByName(view: TripView | null): Record<string, string[]> | null {
  if (!view) return null;
  const names = Object.fromEntries(view.members.map((m) => [m.member_id, m.display_name]));
  return Object.fromEntries(Object.entries(view.fits).map(([poi, ids]) => [poi, ids.map((id) => names[id] ?? id)]));
}

function tomorrow(): string {
  const d = new Date();
  d.setDate(d.getDate() + 1);
  return d.toISOString().slice(0, 10);
}

function errorText(e: unknown): string {
  return e instanceof PlannerError ? e.message : "Something went wrong in the page.";
}

// your preferences

function MemberForm({
  pois,
  value,
  onChange,
}: {
  pois: PoiSummary[];
  value: MemberPrefs;
  onChange: (p: MemberPrefs) => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState({ must: "", avoid: "" });
  const byName = new Map(pois.map((p) => [p.name, p.poi_id]));
  const nameOf = new Map(pois.map((p) => [p.poi_id, p.name]));

  function toggleInterest(key: string) {
    const has = value.interests.includes(key);
    if (!has && value.interests.length >= 5) return;
    const interests = has ? value.interests.filter((k) => k !== key) : [...value.interests, key];
    onChange({ ...value, interests, starred: value.starred.filter((s) => interests.includes(s)) });
  }

  function toggleStar(key: string) {
    const has = value.starred.includes(key);
    if (!has && value.starred.length >= 2) return;
    onChange({ ...value, starred: has ? value.starred.filter((k) => k !== key) : [...value.starred, key] });
  }

  function addPlace(kind: "must_visit" | "avoid", field: "must" | "avoid") {
    const poiId = byName.get(draft[field].trim());
    if (!poiId) return;
    if (!value[kind].includes(poiId)) onChange({ ...value, [kind]: [...value[kind], poiId] });
    setDraft({ ...draft, [field]: "" });
  }

  return (
    <>
      <fieldset className="field">
        <legend>Your interests (up to 5, star up to 2)</legend>
        <div className="toggles">
          {INTERESTS.map((i) => (
            <span key={i.key} className="interest-pick">
              <button
                type="button"
                aria-pressed={value.interests.includes(i.key)}
                className={value.interests.includes(i.key) ? "toggle on" : "toggle"}
                onClick={() => toggleInterest(i.key)}
              >
                {i.label}
              </button>
              {value.interests.includes(i.key) && (
                <button
                  type="button"
                  className={value.starred.includes(i.key) ? "star on" : "star"}
                  aria-pressed={value.starred.includes(i.key)}
                  aria-label={`Star ${i.label}`}
                  onClick={() => toggleStar(i.key)}
                >
                  {value.starred.includes(i.key) ? "★" : "☆"}
                </button>
              )}
            </span>
          ))}
        </div>
      </fieldset>

      <fieldset className="field">
        <legend>Pace</legend>
        <div className="segmented" role="radiogroup">
          {PACES.map((p) => (
            <button
              key={p.key}
              type="button"
              role="radio"
              aria-checked={value.pace === p.key}
              className={value.pace === p.key ? "toggle on" : "toggle"}
              onClick={() => onChange({ ...value, pace: p.key })}
            >
              {p.label}
            </button>
          ))}
        </div>
      </fieldset>

      <label className="field">
        <span>Your budget (INR per person)</span>
        <input
          type="number"
          min={100}
          step={100}
          required
          value={value.budget_per_person}
          onChange={(e) => onChange({ ...value, budget_per_person: Number(e.target.value) })}
        />
      </label>

      {(["must_visit", "avoid"] as const).map((kind) => {
        const field = kind === "must_visit" ? "must" : "avoid";
        return (
          <div className="field" key={kind}>
            <label htmlFor={`${id}-${field}`}>{kind === "must_visit" ? "Must see (optional)" : "Avoid (optional)"}</label>
            <div className="inline">
              <input
                id={`${id}-${field}`}
                list={`${id}-places`}
                autoComplete="off"
                value={draft[field]}
                onChange={(e) => setDraft({ ...draft, [field]: e.target.value })}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addPlace(kind, field);
                  }
                }}
              />
              <button type="button" className="secondary" onClick={() => addPlace(kind, field)}>
                Add
              </button>
            </div>
            {value[kind].length > 0 && (
              <ul className="chosen">
                {value[kind].map((poiId) => (
                  <li key={poiId}>
                    {nameOf.get(poiId) ?? poiId}
                    <button
                      type="button"
                      className="remove"
                      aria-label={`Remove ${nameOf.get(poiId) ?? poiId}`}
                      onClick={() => onChange({ ...value, [kind]: value[kind].filter((x) => x !== poiId) })}
                    >
                      Remove
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
      <datalist id={`${id}-places`}>
        {pois.map((p) => (
          <option key={p.poi_id} value={p.name} />
        ))}
      </datalist>
    </>
  );
}

const DEFAULT_PREFS: MemberPrefs = {
  interests: ["nature", "viewpoint"],
  starred: [],
  pace: "balanced",
  budget_per_person: 3000,
  must_visit: [],
  avoid: [],
};

// create or join

export function GroupStart({
  pois,
  joinCode,
  onMember,
}: {
  pois: PoiSummary[];
  joinCode: string;
  onMember: (m: Membership) => void;
}) {
  const [mode, setMode] = useState<"create" | "join">(joinCode ? "join" : "create");
  const [name, setName] = useState("");
  const [tripName, setTripName] = useState("Munnar with friends");
  const [startDate, setStartDate] = useState(tomorrow());
  const [days, setDays] = useState(2);
  const [code, setCode] = useState(joinCode);
  const [prefs, setPrefs] = useState<MemberPrefs>(DEFAULT_PREFS);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (joinCode) {
      setCode(joinCode);
      setMode("join");
    }
  }, [joinCode]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return setProblem("Enter your name.");
    if (prefs.interests.length === 0) return setProblem("Choose at least one interest.");
    setBusy(true);
    setProblem(null);
    try {
      if (mode === "create") {
        const made = await groupApi.create({
          name: tripName,
          region: "munnar",
          start_date: startDate,
          days,
          creator: { display_name: name.trim(), preferences: prefs },
        });
        const m = { code: made.trip_code, member_id: made.member_id, token: made.member_token };
        saveMembership(m);
        onMember(m);
      } else {
        const clean = code.trim().toUpperCase();
        const joined = await groupApi.join(clean, name.trim(), prefs);
        const m = { code: clean, member_id: joined.member_id, token: joined.member_token };
        saveMembership(m);
        onMember(m);
      }
    } catch (err) {
      setProblem(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="plan-form group-form" aria-label={mode === "create" ? "Create a group trip" : "Join a group trip"} onSubmit={submit}>
      <div className="segmented" role="radiogroup" aria-label="Create or join">
        <button type="button" role="radio" aria-checked={mode === "create"} className={mode === "create" ? "toggle on" : "toggle"} onClick={() => setMode("create")}>
          New group trip
        </button>
        <button type="button" role="radio" aria-checked={mode === "join"} className={mode === "join" ? "toggle on" : "toggle"} onClick={() => setMode("join")}>
          Join with a code
        </button>
      </div>

      {mode === "create" ? (
        <>
          <label className="field">
            <span>Trip name</span>
            <input value={tripName} maxLength={80} onChange={(e) => setTripName(e.target.value)} />
          </label>
          <div className="field-row">
            <label className="field">
              <span>Start date</span>
              <input type="date" value={startDate} required onChange={(e) => setStartDate(e.target.value)} />
            </label>
            <label className="field">
              <span>Days</span>
              <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
                {[1, 2, 3, 4].map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </>
      ) : (
        <label className="field">
          <span>Trip code</span>
          <input
            value={code}
            required
            maxLength={6}
            autoCapitalize="characters"
            placeholder="K7P4QH"
            className="mono"
            onChange={(e) => setCode(e.target.value.toUpperCase())}
          />
        </label>
      )}

      <label className="field">
        <span>Your name</span>
        <input value={name} maxLength={40} required onChange={(e) => setName(e.target.value)} />
      </label>

      <MemberForm pois={pois} value={prefs} onChange={setPrefs} />

      {problem && (
        <p className="form-problem" role="alert">
          {problem}
        </p>
      )}
      <button type="submit" className="primary" disabled={busy}>
        {busy ? "Saving" : mode === "create" ? "Create trip" : "Join trip"}
      </button>
    </form>
  );
}

// members, invite, satisfaction, plan

export function MembersPanel({
  membership,
  view,
  pois,
  planning,
  onPlan,
  onLeave,
  onSaved,
}: {
  membership: Membership;
  view: TripView | null;
  pois: PoiSummary[];
  planning: boolean;
  onPlan?: () => void;
  onLeave?: () => void;
  onSaved?: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const [editing, setEditing] = useState(false);
  const me = view?.members.find((m) => m.member_id === membership.member_id);
  const [prefs, setPrefs] = useState<MemberPrefs | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const satisfaction = new Map((view?.member_satisfaction ?? []).map((s) => [s.member_id, s]));
  const link = inviteLink(membership.code);

  async function copy() {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  }

  async function save() {
    if (!prefs) return;
    try {
      await groupApi.update(membership, prefs);
      setEditing(false);
      setProblem(null);
      onSaved?.();
    } catch (e) {
      setProblem(errorText(e));
    }
  }

  return (
    <section className="members" aria-label="Group">
      <div className="members-head">
        <h2>{view?.trip.name ?? "Group trip"}</h2>
        <span className="trip-code mono" aria-label="Trip code">
          {membership.code}
        </span>
      </div>
      <div className="invite">
        <input readOnly value={link} aria-label="Invite link" className="mono small" onFocus={(e) => e.target.select()} />
        <button type="button" className="secondary small-btn" onClick={copy}>
          {copied ? "Copied" : "Copy link"}
        </button>
      </div>

      {!view ? (
        <p className="small muted">Loading the trip</p>
      ) : (
        <ul className="member-list">
          {view.members.map((m) => {
            const s = satisfaction.get(m.member_id);
            return (
              <li key={m.member_id}>
                <div className="member-line">
                  <strong>{m.display_name}</strong>
                  {m.member_id === membership.member_id && <span className="tag tag-plain">You</span>}
                  <span className="small muted">
                    {m.interests.map((i) => (m.starred.includes(i) ? `${i} ★` : i)).join(", ")} · {m.pace} · ₹{m.budget_per_person} pp
                  </span>
                </div>
                {s && (
                  <div className="fit-row" aria-label={`${m.display_name}: ${s.matching_stops} matching stops`}>
                    <span className="fit-bar" aria-hidden="true">
                      <span style={{ width: `${Math.round(s.fit * 100)}%` }} className={s.served ? "" : "is-warning"} />
                    </span>
                    <span className="small mono">
                      {s.matching_stops} stops · per day {s.per_day.join(" / ")}
                    </span>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {view?.warnings?.map((w) => (
        <p key={w} className="small warn-text">
          {w}
        </p>
      ))}

      {editing && prefs ? (
        <div className="plan-form">
          <MemberForm pois={pois} value={prefs} onChange={setPrefs} />
          {problem && (
            <p className="form-problem" role="alert">
              {problem}
            </p>
          )}
          <div className="menu-actions">
            <button type="button" className="primary" onClick={save}>
              Save my preferences
            </button>
            <button type="button" className="secondary" onClick={() => setEditing(false)}>
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <div className="menu-actions">
          {onPlan && (
            <button type="button" className="primary" disabled={planning || !view} onClick={onPlan}>
              {planning ? "Planning for the group" : view?.head_itinerary_id ? "Plan again for the group" : "Plan for the group"}
            </button>
          )}
          {me && (
            <button
              type="button"
              className="secondary"
              onClick={() => {
                setPrefs({ interests: me.interests, starred: me.starred, pace: me.pace, budget_per_person: me.budget_per_person, must_visit: me.must_visit, avoid: me.avoid });
                setEditing(true);
              }}
            >
              My preferences
            </button>
          )}
          {onLeave && (
            <button type="button" className="link" onClick={onLeave}>
              Use another trip
            </button>
          )}
        </div>
      )}
    </section>
  );
}

export type { GroupPlanResponse, Membership, TripView };
