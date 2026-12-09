// Recommended for you (Discover; docs/webapp/2_DESIGN.md section 8), only when the server reports `discover`.
// A card under the day's stops opens a sheet of swipeable place cards: category, name, one-line reasons from the data,
// badges, one in five marked "Hidden gem", and "Add to trip" (POST .../edit insert_stop, best position on the day the
// place fits). A search box filters the list (place search); adding is the import.
import { useEffect, useMemo, useState } from "react";
import type { Editor } from "@shared/editor/useEditor";
import { categoryLabel } from "@shared/format";
import { ApiError } from "@shared/runtimeApi";
import type { DiscoverItem, Itinerary } from "@shared/types";
import { runtime } from "../../services";
import { Icon } from "../../shell/icons";
import { ErrorLine } from "../../ui/Feedback";
import { Skeleton } from "../../ui/Brand";
import { Sheet } from "../../ui/Sheet";

export function DiscoverCard({ itinerary, editor, day }: { itinerary: Itinerary; editor: Editor; day: number }) {
  const [items, setItems] = useState<DiscoverItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const inTrip = useMemo(() => new Set(itinerary.days.flatMap((d) => d.visits.map((v) => v.poi_id))), [itinerary]);

  useEffect(() => {
    let alive = true;
    runtime
      .getDiscover(itinerary.itinerary_id)
      .then((list) => alive && (setItems(list), setError(null)))
      .catch((e: unknown) => alive && setError(e instanceof ApiError ? e.message : "Recommendations are not available right now."));
    return () => {
      alive = false;
    };
  }, [itinerary.itinerary_id]);

  const fresh = (items ?? []).filter((i) => !inTrip.has(i.poi_id));
  if (error) return <ErrorLine text={error} testId="discover-error" />;
  if (items === null) return <Skeleton label="Finding places you may like" lines={2} />;
  if (fresh.length === 0) return null;

  return (
    <>
      <section className="card discover-teaser" data-testid="discover-card">
        <Icon name="sparkle" size={22} />
        <div>
          <h2 className="card-title">Recommended for you</h2>
          <p className="small muted">
            {fresh.length} {fresh.length === 1 ? "place" : "places"} that fit this trip{fresh.some((i) => i.hidden_gem) ? ", including a hidden gem" : ""}.
          </p>
        </div>
        <button type="button" className="button button-small" onClick={() => setOpen(true)} data-testid="discover-open">
          See them
        </button>
      </section>
      {open && <DiscoverSheet items={fresh} editor={editor} day={day} onClose={() => setOpen(false)} />}
    </>
  );
}

function DiscoverSheet({ items, editor, day, onClose }: { items: DiscoverItem[]; editor: Editor; day: number; onClose: () => void }) {
  const [query, setQuery] = useState("");
  const [problem, setProblem] = useState<Record<string, string>>({});
  const [adding, setAdding] = useState<string | null>(null);
  const shown = items.filter((i) => `${i.name} ${categoryLabel(i.category)}`.toLowerCase().includes(query.trim().toLowerCase()));

  async function add(item: DiscoverItem) {
    setAdding(item.poi_id);
    const target = item.day ?? day;
    const result = await editor.commit({ op: "insert_stop", day: target, poi_id: item.poi_id, position: "best" });
    setAdding(null);
    if (result.ok) {
      editor.say(`Added ${item.name} to day ${target}.`);
      onClose();
    } else {
      setProblem((p) => ({ ...p, [item.poi_id]: result.message }));
    }
  }

  return (
    <Sheet title="Recommended for you" onClose={onClose} testId="discover-sheet">
      <label className="field discover-search">
        <span>Search these places</span>
        <input type="search" value={query} placeholder="Tea, waterfall, temple…" onChange={(e) => setQuery(e.target.value)} data-testid="discover-search" />
      </label>
      {shown.length === 0 ? (
        <p className="small muted">No place matches “{query}”.</p>
      ) : (
        <ul className="discover-stack" aria-label="Recommended places">
          {shown.map((item) => (
            <li key={item.poi_id} className={`discover-item${item.hidden_gem ? " is-gem" : ""}`} data-testid="discover-item">
              <div className="discover-top">
                <span className="badge">{categoryLabel(item.category)}</span>
                {item.hidden_gem && (
                  <span className="badge badge-warn" data-testid="hidden-gem">
                    Hidden gem
                  </span>
                )}
              </div>
              <p className="discover-name">{item.name}</p>
              <ul className="discover-reasons small">
                {item.reasons.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
              {item.badges.length > 0 && (
                <p className="discover-badges">
                  {item.badges.map((b) => (
                    <span key={b} className="badge">
                      {b}
                    </span>
                  ))}
                </p>
              )}
              <button type="button" className="button button-small button-sage" disabled={adding !== null} onClick={() => void add(item)} data-testid="discover-add">
                {adding === item.poi_id ? "Adding…" : `Add to day ${item.day ?? day}`}
              </button>
              <ErrorLine text={problem[item.poi_id] ?? null} />
            </li>
          ))}
        </ul>
      )}
    </Sheet>
  );
}
