// Console: the place review queue (GET /api/places/review). Records the pipeline could not settle (ambiguous match,
// unmapped taxonomy, conflicting opening days, ...) with the chosen values next to every raw source, and Approve or
// Edit with the monitor token (POST /api/places/{poi_id}/review; each action writes an audit row).
import { useCallback, useEffect, useMemo, useState } from "react";
import { MOCK_PLAN, MockBackend } from "@shared/mock";
import { MockRuntime } from "@shared/mockRuntime";
import { ApiError, httpRuntime, type RuntimeApi } from "@shared/runtimeApi";
import type { PlaceReviewItem } from "@shared/types";
import "./places.css";

const TOKEN_KEY = "orbis.console.monitorToken";

function readToken(): string {
  try {
    return sessionStorage.getItem(TOKEN_KEY) ?? "";
  } catch {
    return "";
  }
}

function show(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return String(value);
  return JSON.stringify(value);
}

const FIELDS = ["name", "category", "phone", "website", "opening_hours", "status", "rating", "address"] as const;

export function PlacesReview({ example }: { example: boolean }) {
  const runtime: RuntimeApi = useMemo(() => (example ? new MockRuntime(() => new MockBackend(MOCK_PLAN.itinerary), { latencyMs: 0 }) : httpRuntime), [example]);
  const [items, setItems] = useState<PlaceReviewItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [token, setToken] = useState(readToken());
  const [busy, setBusy] = useState<string | null>(null);
  const [edits, setEdits] = useState<Record<string, Record<string, string>>>({});
  const [done, setDone] = useState<string[]>([]);

  const load = useCallback(() => {
    setError(null);
    runtime
      .getPlaceReview()
      .then(setItems)
      .catch((e: unknown) => setError(e instanceof ApiError ? e.message : "The review list could not be loaded."));
  }, [runtime]);

  useEffect(load, [load]);

  async function act(item: PlaceReviewItem, action: "approve" | "edit") {
    setBusy(item.poi_id);
    setError(null);
    try {
      sessionStorage.setItem(TOKEN_KEY, token);
    } catch {
      /* storage blocked: the token lasts for this page */
    }
    try {
      const fields = action === "edit" ? Object.fromEntries(Object.entries(edits[item.poi_id] ?? {}).filter(([, v]) => v.trim())) : undefined;
      await runtime.reviewPlace(item.poi_id, { action, fields }, token.trim());
      setDone((d) => [...d, item.poi_id]);
      if (!example) load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The review could not be saved.");
    } finally {
      setBusy(null);
    }
  }

  const list = (items ?? []).filter((i) => !done.includes(i.poi_id));

  return (
    <main className="places-review" aria-label="Place review">
      <h1>Places to check</h1>
      <p className="muted">
        Curated records the pipeline flagged. The chosen value is on the left, every source's raw record on the right. Approve marks the fields as checked; Edit sets
        them by hand. Both are logged.
      </p>
      <label className="token">
        Monitor token <input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} data-testid="review-token" />
      </label>
      {error && <p className="banner warn">{error}</p>}
      {items === null && !error && <p>Loading…</p>}
      {items !== null && list.length === 0 && <p data-testid="review-empty">Nothing to check.</p>}
      {list.map((item) => (
        <article key={item.poi_id} className="review-card" data-testid="review-item">
          <header>
            <h2>{item.place.name ?? item.poi_id}</h2>
            <span className="mono">{item.poi_id}</span>
            <span className="reasons">{item.place.verification_reasons.join(", ")}</span>
          </header>
          <div className="review-grid">
            <table>
              <thead>
                <tr>
                  <th>Field</th>
                  <th>Chosen</th>
                  <th>From</th>
                  <th>Edit</th>
                </tr>
              </thead>
              <tbody>
                {FIELDS.map((f) => (
                  <tr key={f}>
                    <th scope="row">{f.replace("_", " ")}</th>
                    <td>{show(item.place[f])}</td>
                    <td>{item.place.provenance[f]?.source ?? "—"}</td>
                    <td>
                      {(f === "phone" || f === "website" || f === "name") && (
                        <input
                          aria-label={`New ${f}`}
                          value={edits[item.poi_id]?.[f] ?? ""}
                          onChange={(e) => setEdits((x) => ({ ...x, [item.poi_id]: { ...(x[item.poi_id] ?? {}), [f]: e.target.value } }))}
                        />
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="raw-sources">
              {item.raw.length === 0 && <p className="muted">No raw payloads stored (base record only).</p>}
              {item.raw.map((r, i) => (
                <details key={`${r.source}-${i}`}>
                  <summary>
                    {r.source} · {r.fetched_at}
                  </summary>
                  <pre>{JSON.stringify(r.payload, null, 2).slice(0, 4000)}</pre>
                </details>
              ))}
              {item.place.conflicts.length > 0 && (
                <ul className="conflicts">
                  {item.place.conflicts.map((c, i) => (
                    <li key={i}>
                      {c.field}: kept {show(c.chosen)} ({c.chosen_source}) over {show(c.other)} ({c.other_source})
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
          <div className="actions">
            <button type="button" className="primary" disabled={busy !== null || !token.trim()} onClick={() => void act(item, "approve")} data-testid="review-approve">
              Approve
            </button>
            <button type="button" disabled={busy !== null || !token.trim()} onClick={() => void act(item, "edit")}>
              Save edits
            </button>
          </div>
        </article>
      ))}
    </main>
  );
}
