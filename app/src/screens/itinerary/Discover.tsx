// Recommended for you (Discover; docs/webapp/2_DESIGN.md section 8) plus M4 place search & provisional import.
import { useEffect, useMemo, useState, type FormEvent } from "react";
import type { Editor } from "@shared/editor/useEditor";
import { categoryLabel } from "@shared/format";
import { ApiError } from "@shared/runtimeApi";
import type { DiscoverItem, Itinerary, PlaceImportResponse, PlaceSearchItem } from "@shared/types";
import { runtime } from "../../services";
import { Icon } from "../../shell/icons";
import { ErrorLine } from "../../ui/Feedback";
import { Skeleton } from "../../ui/Brand";
import { Sheet } from "../../ui/Sheet";

const IMPORT_UNAVAILABLE_MSG = "Place import is not set up on this server.";

export function DiscoverCard({
  itinerary,
  editor,
  day,
  placeSearch = false,
}: {
  itinerary: Itinerary;
  editor: Editor;
  day: number;
  placeSearch?: boolean;
}) {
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
  if (fresh.length === 0 && !placeSearch) return null;

  return (
    <>
      <section className="card discover-teaser" data-testid="discover-card">
        <Icon name="sparkle" size={22} />
        <div>
          <h2 className="card-title">Recommended for you</h2>
          <p className="small muted">
            {fresh.length > 0
              ? `${fresh.length} ${fresh.length === 1 ? "place" : "places"} that fit this trip${fresh.some((i) => i.hidden_gem) ? ", including a hidden gem" : ""}.`
              : "Search for more places to add to your trip."}
          </p>
        </div>
        <button type="button" className="button button-small" onClick={() => setOpen(true)} data-testid="discover-open">
          See them
        </button>
      </section>
      {open && (
        <DiscoverSheet
          itinerary={itinerary}
          items={fresh}
          editor={editor}
          day={day}
          placeSearch={placeSearch}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}

function tripAnchor(itinerary: Itinerary): { lat?: number; lon?: number } {
  if (itinerary.start) return { lat: itinerary.start.lat, lon: itinerary.start.lon };
  const first = itinerary.days.flatMap((d) => d.visits)[0];
  return first ? { lat: first.lat, lon: first.lon } : {};
}

function importErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 503 && !err.message) return IMPORT_UNAVAILABLE_MSG;
    return err.message || IMPORT_UNAVAILABLE_MSG;
  }
  return "Could not import this place right now.";
}

function DiscoverSheet({
  itinerary,
  items,
  editor,
  day,
  placeSearch,
  onClose,
}: {
  itinerary: Itinerary;
  items: DiscoverItem[];
  editor: Editor;
  day: number;
  placeSearch: boolean;
  onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const [problem, setProblem] = useState<Record<string, string>>({});
  const [adding, setAdding] = useState<string | null>(null);

  // Remote/local catalog search (GET /api/places/search)
  const [searchResults, setSearchResults] = useState<PlaceSearchItem[] | null>(null);
  const [searchSource, setSearchSource] = useState<string | null>(null);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);

  // Import state (POST /api/places/import, confirmation required)
  const [pendingImport, setPendingImport] = useState<PlaceSearchItem | null>(null);
  const [importing, setImporting] = useState(false);
  const [imported, setImported] = useState<PlaceImportResponse | null>(null);
  const [importError, setImportError] = useState<string | null>(null);

  const shown = items.filter((i) => `${i.name} ${categoryLabel(i.category)}`.toLowerCase().includes(query.trim().toLowerCase()));
  const anchor = useMemo(() => tripAnchor(itinerary), [itinerary]);

  async function runPlaceSearch(rawQuery: string) {
    const trimmed = rawQuery.trim();
    if (!placeSearch || !trimmed) {
      setSearchResults(null);
      setSearchSource(null);
      setSearchError(null);
      setSearchLoading(false);
      return;
    }
    setSearchLoading(true);
    setSearchError(null);
    try {
      const res = await runtime.searchPlaces(trimmed, anchor.lat, anchor.lon);
      setSearchResults(res.results);
      setSearchSource(res.source);
    } catch (err: unknown) {
      setSearchResults(null);
      setSearchError(err instanceof ApiError ? err.message : "Could not search places right now.");
    } finally {
      setSearchLoading(false);
    }
  }

  useEffect(() => {
    const trimmed = query.trim();
    if (!placeSearch || trimmed.length < 2) {
      setSearchResults(null);
      setSearchSource(null);
      setSearchError(null);
      setSearchLoading(false);
      return;
    }
    let alive = true;
    const handle = globalThis.setTimeout(() => {
      if (!alive) return;
      setSearchLoading(true);
      setSearchError(null);
      runtime
        .searchPlaces(trimmed, anchor.lat, anchor.lon)
        .then((res) => {
          if (!alive) return;
          setSearchResults(res.results);
          setSearchSource(res.source);
        })
        .catch((err: unknown) => {
          if (!alive) return;
          setSearchResults(null);
          setSearchError(err instanceof ApiError ? err.message : "Could not search places right now.");
        })
        .finally(() => {
          if (alive) setSearchLoading(false);
        });
    }, 250);
    return () => {
      alive = false;
      globalThis.clearTimeout(handle);
    };
  }, [query, placeSearch, anchor.lat, anchor.lon]);

  function handleSearchSubmit(e: FormEvent) {
    e.preventDefault();
    void runPlaceSearch(query);
  }

  async function confirmImport() {
    if (!pendingImport?.google_place_id) return;
    setImporting(true);
    setImportError(null);
    try {
      const res = await runtime.importPlace(pendingImport.google_place_id, itinerary.region || "munnar");
      setImported(res);
      setPendingImport(null);
    } catch (err: unknown) {
      setImportError(importErrorMessage(err));
      setPendingImport(null);
    } finally {
      setImporting(false);
    }
  }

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

  async function addLocalKey(poiKey: string, name: string) {
    setAdding(poiKey);
    const result = await editor.commit({ op: "insert_stop", day, poi_id: poiKey, position: "best" });
    setAdding(null);
    if (result.ok) {
      editor.say(`Added ${name} to day ${day}.`);
      onClose();
    } else {
      setProblem((p) => ({ ...p, [poiKey]: result.message }));
    }
  }

  return (
    <Sheet title="Recommended for you" onClose={onClose} testId="discover-sheet">
      <form className="discover-search-row" onSubmit={handleSearchSubmit}>
        <label className="field discover-search">
          <span>{placeSearch ? "Search places" : "Search these places"}</span>
          <input
            type="search"
            value={query}
            placeholder="Tea, waterfall, temple…"
            onChange={(e) => setQuery(e.target.value)}
            data-testid="discover-search"
          />
        </label>
        {placeSearch && (
          <button
            type="submit"
            className="button button-small"
            disabled={!query.trim() || searchLoading}
            data-testid="place-search-submit"
          >
            {searchLoading ? "Searching…" : "Find place"}
          </button>
        )}
      </form>

      {shown.length === 0 ? (
        <p className="small muted">No recommended card matches “{query}”.</p>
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
                    <span key={`${b.kind}:${b.text}`} className={`badge badge-${b.level}`}>
                      {b.text}
                    </span>
                  ))}
                </p>
              )}
              <button
                type="button"
                className="button button-small button-sage"
                disabled={adding !== null}
                onClick={() => void add(item)}
                data-testid="discover-add"
              >
                {adding === item.poi_id ? "Adding…" : `Add to day ${item.day ?? day}`}
              </button>
              <ErrorLine text={problem[item.poi_id] ?? null} />
            </li>
          ))}
        </ul>
      )}

      {placeSearch && (
        <section className="place-search-section" data-testid="place-search-section">
          {searchLoading && (
            <p className="small muted" data-testid="place-search-loading">
              Searching places…
            </p>
          )}
          <ErrorLine text={searchError} testId="place-search-error" />

          {pendingImport && (
            <div className="card import-confirm" role="alertdialog" aria-label="Confirm place import" data-testid="import-confirm">
              <p className="small">
                Import <strong>{pendingImport.name}</strong> into your Orbis catalog for future trips?
              </p>
              <div className="row-actions">
                <button
                  type="button"
                  className="button button-small button-primary"
                  disabled={importing}
                  onClick={() => void confirmImport()}
                  data-testid="import-confirm-yes"
                >
                  {importing ? "Importing…" : "Confirm import"}
                </button>
                <button
                  type="button"
                  className="button button-small"
                  disabled={importing}
                  onClick={() => setPendingImport(null)}
                  data-testid="import-confirm-cancel"
                >
                  Cancel
                </button>
              </div>
            </div>
          )}

          <ErrorLine text={importError} testId="import-error" />

          {imported && (
            <div className="card import-result" data-testid="import-result">
              <div className="discover-top">
                <span className="badge">{categoryLabel(imported.poi.category)}</span>
                <span className="badge badge-warn" data-testid="import-confidence">
                  {imported.confidence}
                </span>
              </div>
              <p className="discover-name">{imported.poi.name}</p>
              {imported.defaulted.length > 0 && (
                <p className="small muted" data-testid="import-defaulted">
                  Defaulted fields: {imported.defaulted.join(", ")}.
                </p>
              )}
              {imported.poi.season_note && <p className="small muted">Typical climate (not a forecast): {imported.poi.season_note}</p>}
            </div>
          )}

          {!searchLoading && searchResults !== null && searchResults.length === 0 && (
            <p className="small muted" data-testid="place-search-empty">
              No places found for “{query.trim()}”.
            </p>
          )}

          {searchResults && searchResults.length > 0 && (
            <div data-testid="place-search-results">
              <p className="small muted place-search-heading">
                Search results ({searchSource === "google" ? "Google Places" : "Local catalog"})
              </p>
              <ul className="place-search-list plain-list">
                {searchResults.map((res, idx) => {
                  const key = res.google_place_id ?? res.poi_key ?? `${res.name}:${idx}`;
                  return (
                    <li key={key} className="place-search-item" data-testid="place-search-item">
                      <div className="place-search-info">
                        <p className="place-search-name">{res.name}</p>
                        <p className="small muted">
                          {res.types.slice(0, 2).map((t) => categoryLabel(t)).join(" · ")}
                          {typeof res.rating === "number"
                            ? `${res.types.length ? " · " : ""}${res.rating.toFixed(1)} of 5${
                                typeof res.rating_count === "number" ? ` (${res.rating_count.toLocaleString("en-IN")})` : ""
                              }`
                            : ""}
                        </p>
                      </div>
                      {res.google_place_id ? (
                        <button
                          type="button"
                          className="button button-small"
                          disabled={importing}
                          onClick={() => {
                            setImportError(null);
                            setImported(null);
                            setPendingImport(res);
                          }}
                          data-testid="place-import-btn"
                        >
                          Import
                        </button>
                      ) : res.poi_key ? (
                        <button
                          type="button"
                          className="button button-small button-sage"
                          disabled={adding !== null}
                          onClick={() => void addLocalKey(res.poi_key as string, res.name)}
                          data-testid="place-local-add"
                        >
                          {adding === res.poi_key ? "Adding…" : `Add to day ${day}`}
                        </button>
                      ) : null}
                      {res.poi_key && <ErrorLine text={problem[res.poi_key] ?? null} />}
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </section>
      )}
    </Sheet>
  );
}
