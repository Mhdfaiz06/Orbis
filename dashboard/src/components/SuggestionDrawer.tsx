import { useEffect, useRef } from "react";

import { Est, FlagBadges } from "../edit/Badges";
import { estimateLabel } from "@shared/editor/labels";
import type { DrawerState, Editor } from "@shared/editor/useEditor";
import { categoryLabel, rupees } from "@shared/format";
import type { Suggestion } from "@shared/types";

interface Props {
  drawer: DrawerState;
  editor: Editor;
  onGhost: (s: Suggestion | null) => void;
}

function extraText(s: Suggestion): string {
  const minutes = s.slot.extra_minutes;
  const drive = `${minutes >= 0 ? "+" : "−"}${Math.abs(minutes)} min drive`;
  return s.slot.extra_cost > 0 ? `${drive} · +${rupees(s.slot.extra_cost)}` : drive;
}

export function SuggestionDrawer({ drawer, editor, onGhost }: Props) {
  const ref = useRef<HTMLElement>(null);

  useEffect(() => {
    ref.current?.scrollIntoView({ block: "nearest" });
  }, [drawer.title]);

  useEffect(() => () => onGhost(null), [onGhost]);

  return (
    <section ref={ref} className="drawer" aria-label="Suggestions">
      <div className="drawer-head">
        <h2>{drawer.title}</h2>
        <button type="button" className="link" onClick={editor.closeDrawer}>
          Close
        </button>
      </div>
      <p className="small muted">Day {drawer.day}. Places that fit this slot, from the trip&apos;s ranked list.</p>
      {drawer.loading && <p className="muted">Finding places</p>}
      {!drawer.loading && drawer.items.length === 0 && <p className="muted">Nothing else fits this slot.</p>}
      <ul className="suggestions">
        {drawer.items.map((s) => (
          <li
            key={s.poi_id}
            className="suggestion"
            onMouseEnter={() => onGhost(s)}
            onMouseLeave={() => onGhost(null)}
            onFocus={() => onGhost(s)}
          >
            <div className="card-head">
              <span className="card-name">{s.name}</span>
              <span className="num card-time">
                {s.slot.arrival}–{s.slot.departure}
              </span>
            </div>
            <div className="card-meta">
              <span>{categoryLabel(s.category)}</span>
              <span className="num">{extraText(s)}</span>
              {s.opens && s.closes && (
                <span className="num">
                  Open {s.opens}–{s.closes}
                </span>
              )}
              {s.source === "region" && <span className="tag tag-plain">Outside your shortlist</span>}
            </div>
            <FlagBadges flags={s.flags.filter((f) => f.code !== "open")} />
            <p className="card-reason">{s.reason}</p>
            {s.estimates.length > 0 && (
              <p className="small muted estimates">
                {s.estimates.map(estimateLabel).join(", ")} <Est />
              </p>
            )}
            {drawer.problems[s.poi_id] && (
              <p className="problem-text" role="alert">
                {drawer.problems[s.poi_id]}
              </p>
            )}
            <div className="menu-actions">
              <button type="button" className="secondary add" disabled={editor.busy} onClick={() => editor.addSuggestion(s)} aria-label={`Add ${s.name}`}>
                Add
              </button>
              <button type="button" className="link" onClick={() => editor.hideSuggestion(s.poi_id)} aria-label={`Not ${s.name}`}>
                Not this
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
