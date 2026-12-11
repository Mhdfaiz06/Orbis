// 5.4 Group: create a group trip (code + share link), join with a code (?trip=CODE fills it), set my preferences,
// see members and how well the plan fits each, and "Plan together" (organiser). The plan opens in Itinerary.
import { Facts } from "../../ui/Facts";
import { useHome } from "../../home/HomeContext";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { PlannerError } from "@shared/api";
import { longDate } from "@shared/format";
import { saveMembership, savedMembership, type MemberPrefs, type Membership, type TripView } from "@shared/groups";
import { DEMO_GROUP_CODE, groups } from "../../services";
import { usePoll } from "../../shell/usePoll";
import { useTrip } from "../../state/TripContext";
import { ErrorLine } from "../../ui/Feedback";
import { Skeleton } from "../../ui/Brand";
import { DESTINATIONS, INTERESTS, MAX_DAYS, localToday } from "../plan/planForm";
import {
  GROUP_POLL_MS,
  PACES,
  defaultPrefs,
  normaliseCode,
  prefsProblem,
  readCurrentGroup,
  shareLink,
  toggleInterest,
  toggleStar,
  tripCodeFromUrl,
  writeCurrentGroup,
} from "./groupLogic";

const errorText = (e: unknown, fallback: string) => (e instanceof PlannerError ? e.message : fallback);

function addDays(iso: string, n: number) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}

export default function GroupScreen({ onPlanned }: { onPlanned: () => void }) {
  const invited = tripCodeFromUrl(window.location.search);
  const [code, setCode] = useState<string | null>(() => {
    const current = readCurrentGroup();
    if (invited && !savedMembership(invited)) return null; // an invite for a trip this device has not joined
    return invited ?? current;
  });
  const membership = code ? savedMembership(code) : null;

  const enter = (m: Membership) => {
    saveMembership(m);
    writeCurrentGroup(m.code);
    setCode(m.code);
  };

  const leave = () => {
    writeCurrentGroup(null);
    setCode(null);
  };

  const home = useHome();
  return (
    <>
      <h1 className={home ? "sr-only" : "screen-title"}>Group</h1>
      {membership ? <GroupView membership={membership} onLeave={leave} onPlanned={onPlanned} /> : <GroupStart invitedCode={invited} onEnter={enter} />}
    </>
  );
}

function GroupStart({ invitedCode, onEnter }: { invitedCode: string | null; onEnter: (m: Membership) => void }) {
  const [mode, setMode] = useState<"join" | "create">(invitedCode ? "join" : "create");
  const [name, setName] = useState("");
  const [code, setCode] = useState(invitedCode ?? "");
  const [tripName, setTripName] = useState("Munnar with friends");
  const [region, setRegion] = useState(DESTINATIONS[0].region);
  const [start, setStart] = useState(() => addDays(localToday(), 7));
  const [days, setDays] = useState(2);
  const [prefs, setPrefs] = useState<MemberPrefs>(defaultPrefs);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problem = !name.trim() ? "Enter your name so the others know who you are." : prefsProblem(prefs) ?? (mode === "join" && normaliseCode(code).length !== 6 ? "Enter the 6-character trip code." : null);
    if (problem) {
      setError(problem);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      if (mode === "create") {
        const created = await groups.create({ name: tripName.trim() || "Group trip", region, start_date: start, days, creator: { display_name: name.trim(), preferences: prefs } });
        onEnter({ code: created.trip_code, member_id: created.member_id, token: created.member_token });
      } else {
        const trip = normaliseCode(code);
        const joined = await groups.join(trip, name.trim(), prefs);
        onEnter({ code: trip, member_id: joined.member_id, token: joined.member_token });
      }
    } catch (e) {
      setError(errorText(e, "That did not work. Try again."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card stack" onSubmit={submit} noValidate data-testid="group-start">
      <div className="chip-row" role="tablist" aria-label="Start or join">
        <button type="button" role="tab" className="chip" aria-selected={mode === "create"} onClick={() => setMode("create")} data-testid="group-mode-create">
          Start a group trip
        </button>
        <button type="button" role="tab" className="chip" aria-selected={mode === "join"} onClick={() => setMode("join")} data-testid="group-mode-join">
          Join with a code
        </button>
      </div>
      {invitedCode && mode === "join" && <p className="banner small">You were invited to trip {invitedCode}. Add your name and what you enjoy.</p>}
      {!invitedCode && mode === "join" && DEMO_GROUP_CODE && (
        <p className="banner small" data-testid="demo-code">
          Demo: join Anna’s trip with the code <span className="mono">{DEMO_GROUP_CODE}</span>.
        </p>
      )}

      <label className="field">
        <span>Your name</span>
        <input value={name} maxLength={40} autoComplete="given-name" onChange={(e) => setName(e.target.value)} data-testid="group-name" />
      </label>

      {mode === "join" ? (
        <label className="field">
          <span>Trip code</span>
          <input value={code} maxLength={8} autoCapitalize="characters" className="mono" onChange={(e) => setCode(e.target.value)} data-testid="group-code" />
        </label>
      ) : (
        <>
          <label className="field">
            <span>Trip name</span>
            <input value={tripName} maxLength={60} onChange={(e) => setTripName(e.target.value)} />
          </label>
          <div className="field-row">
            <label className="field">
              <span>Destination</span>
              <select value={region} onChange={(e) => setRegion(e.target.value)}>
                {DESTINATIONS.map((d) => (
                  <option key={d.region} value={d.region}>
                    {d.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Days</span>
              <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
                {Array.from({ length: MAX_DAYS }, (_, i) => i + 1).map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="field">
            <span>Start date</span>
            <input type="date" value={start} min={localToday()} onChange={(e) => setStart(e.target.value)} />
          </label>
        </>
      )}

      <PrefsFields prefs={prefs} onChange={setPrefs} />
      <ErrorLine text={error} testId="group-error" />
      <button type="submit" className="button button-primary button-block" disabled={busy} data-testid="group-submit">
        {busy ? "Please wait…" : mode === "create" ? "Create the group trip" : "Join the trip"}
      </button>
    </form>
  );
}

function PrefsFields({ prefs, onChange }: { prefs: MemberPrefs; onChange: (p: MemberPrefs) => void }) {
  return (
    <>
      <fieldset className="field">
        <legend>What do you enjoy? Star up to two favourites.</legend>
        <div className="chips" data-testid="group-interests">
          {INTERESTS.map((i) => {
            const on = prefs.interests.includes(i.key);
            const starred = prefs.starred.includes(i.key);
            return (
              <span key={i.key} className="interest-pick">
                <button type="button" className="chip" aria-pressed={on} onClick={() => onChange(toggleInterest(prefs, i.key))}>
                  {i.label}
                </button>
                {on && (
                  <button type="button" className="star" aria-pressed={starred} aria-label={`${starred ? "Unstar" : "Star"} ${i.label}`} onClick={() => onChange(toggleStar(prefs, i.key))}>
                    {starred ? "★" : "☆"}
                  </button>
                )}
              </span>
            );
          })}
        </div>
      </fieldset>
      <div className="field-row">
        <label className="field">
          <span>Pace</span>
          <select value={prefs.pace} onChange={(e) => onChange({ ...prefs, pace: e.target.value as MemberPrefs["pace"] })}>
            {PACES.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Budget per person (₹)</span>
          <input type="number" inputMode="numeric" min={1} step={500} value={prefs.budget_per_person} onChange={(e) => onChange({ ...prefs, budget_per_person: Number(e.target.value) })} />
        </label>
      </div>
    </>
  );
}

function GroupView({ membership, onLeave, onPlanned }: { membership: Membership; onLeave: () => void; onPlanned: () => void }) {
  const trip = useTrip();
  const [view, setView] = useState<TripView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [planning, setPlanning] = useState(false);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [editing, setEditing] = useState(false);
  const [copied, setCopied] = useState(false);
  const link = shareLink(membership.code, window.location);
  const me = view?.members.find((m) => m.member_id === membership.member_id) ?? null;

  const load = useCallback(async () => {
    try {
      setView(await groups.view(membership.code));
      setError(null);
    } catch (e) {
      setError(errorText(e, "The group trip could not be loaded."));
    }
  }, [membership.code]);

  usePoll(load, GROUP_POLL_MS, true, membership.code);

  async function planTogether() {
    setPlanning(true);
    setError(null);
    try {
      const response = await groups.plan(membership);
      setWarnings(response.group.warnings);
      trip.adopt(response.itinerary, {
        kind: "group",
        facts: { recommender_mode: response.recommender_mode, warnings: [...response.itinerary.warnings, ...response.group.warnings] },
        trip_code: membership.code,
        member_id: membership.member_id,
        token: membership.token,
      });
      void load();
      onPlanned();
    } catch (e) {
      setError(errorText(e, "The group plan did not finish. Try again."));
    } finally {
      setPlanning(false);
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 3000);
    } catch {
      setCopied(false); // no clipboard permission: the link stays selectable in the box
    }
  }

  async function share() {
    try {
      await navigator.share({ title: "Join my Orbis trip", text: `Join my trip with code ${membership.code}`, url: link });
    } catch (e) {
      if ((e as { name?: string })?.name !== "AbortError") void copy();
    }
  }

  if (!view) {
    return (
      <section className="card">
        {error ? <ErrorLine text={error} /> : <Skeleton label="Loading the group trip…" cards={2} lines={0} />}
        {error && (
          <button type="button" className="button" onClick={onLeave}>
            Forget this group on this device
          </button>
        )}
      </section>
    );
  }

  return (
    <div className="stack" data-testid="group-view">
      <section className="card stack">
        <div className="section-head">
          <h2 className="card-title">{view.trip.name}</h2>
          <span className="trip-code mono" data-testid="trip-code">
            {view.trip.trip_code}
          </span>
        </div>
        <p className="small muted">
          {view.trip.days} {view.trip.days === 1 ? "day" : "days"} from {longDate(view.trip.start_date)}. Share the code or the link.
        </p>
        <div className="invite">
          <input readOnly value={link} aria-label="Invite link" onFocus={(e) => e.target.select()} data-testid="invite-link" />
          {"share" in navigator ? (
            <button type="button" className="button button-small" onClick={() => void share()}>
              Share
            </button>
          ) : (
            <button type="button" className="button button-small" onClick={() => void copy()}>
              {copied ? "Copied" : "Copy"}
            </button>
          )}
        </div>
      </section>

      <section className="card" data-testid="members">
        <h2 className="card-title">Who is coming ({view.members.length})</h2>
        <ul className="plain-list">
          {view.members.map((m) => {
            const fit = view.member_satisfaction.find((s) => s.member_id === m.member_id);
            return (
              <li key={m.member_id} className="member" data-testid="member">
                <p className="member-line">
                  <strong>{m.display_name}</strong>
                  {m.role === "owner" && <span className="badge">Organiser</span>}
                  {m.member_id === membership.member_id && <span className="badge badge-ok">You</span>}
                </p>
                <Facts className="small muted" items={[m.interests.join(", "), m.pace, `₹${m.budget_per_person.toLocaleString("en-IN")} each`]} />
                {fit && (
                  <div className="fit-row small">
                    <span className="fit-bar" aria-hidden="true">
                      <span className={fit.served ? "" : "is-warning"} style={{ width: `${Math.round(fit.fit * 100)}%` }} />
                    </span>
                    <span>
                      {fit.matching_stops} stops for {fit.name}
                      {!fit.served && ", with a day of nothing they like"}
                    </span>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      </section>

      {me && (
        <section className="card stack">
          <div className="section-head">
            <h2 className="card-title">My preferences</h2>
            <button type="button" className="button button-small" onClick={() => setEditing((e) => !e)} data-testid="edit-my-prefs">
              {editing ? "Close" : "Change"}
            </button>
          </div>
          {editing && <MyPrefs membership={membership} initial={me} onSaved={() => (setEditing(false), void load())} />}
        </section>
      )}

      {warnings.length > 0 && (
        <ul className="banner banner-warn warnings">
          {warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
      <ErrorLine text={error} />

      {me?.role === "owner" ? (
        <button type="button" className="button button-primary button-block" disabled={planning} onClick={() => void planTogether()} data-testid="plan-together">
          {planning ? "Planning for everyone…" : view.head_itinerary_id ? "Plan again for everyone" : "Plan together"}
        </button>
      ) : view.head_itinerary_id ? (
        <button type="button" className="button button-primary button-block" onClick={() => void trip.open(view.head_itinerary_id as string).then(onPlanned)} data-testid="open-group-plan">
          Open the group plan
        </button>
      ) : (
        <p className="small muted">The organiser plans once everyone has joined.</p>
      )}
      <button type="button" className="link-button small" onClick={onLeave} data-testid="leave-group">
        Leave this group on this device
      </button>
    </div>
  );
}

function MyPrefs({ membership, initial, onSaved }: { membership: Membership; initial: MemberPrefs; onSaved: () => void }) {
  const [prefs, setPrefs] = useState<MemberPrefs>({
    interests: initial.interests,
    starred: initial.starred,
    pace: initial.pace,
    budget_per_person: initial.budget_per_person,
    must_visit: initial.must_visit,
    avoid: initial.avoid,
  });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => setError(null), [prefs]);

  async function save() {
    const problem = prefsProblem(prefs);
    if (problem) return setError(problem);
    setBusy(true);
    try {
      await groups.update(membership, prefs);
      onSaved();
    } catch (e) {
      setError(errorText(e, "Your preferences were not saved."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack">
      <PrefsFields prefs={prefs} onChange={setPrefs} />
      <ErrorLine text={error} />
      <button type="button" className="button button-primary" disabled={busy} onClick={() => void save()} data-testid="save-my-prefs">
        Save my preferences
      </button>
    </div>
  );
}
