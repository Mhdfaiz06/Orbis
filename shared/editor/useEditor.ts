// Editing state for one itinerary: the head version, the diff being shown, the suggestion
// drawer, undo/redo, the conflict banner and toasts. All calls go through an EditBackend
// (the HTTP API or the offline mock).
import { useCallback, useEffect, useRef, useState } from "react";

import { ConflictError, PlannerError, type EditBackend } from "../api";
import { changedDays } from "./diff";
import type { EditOp, EditResponse, Itinerary, RemoveReason, Suggestion, Violation, Visit } from "../types";

export interface DiffState {
  /** The version the diff starts from (Revert restores it). */
  baseVersion: number;
  before: Itinerary;
}

export interface DrawerState {
  title: string;
  day: number;
  index: number;
  items: Suggestion[];
  loading: boolean;
  /** Per-card messages, e.g. why an Add failed. */
  problems: Record<string, string>;
}

export interface Toast {
  id: number;
  text: string;
  tone: "info" | "error";
  undo?: boolean;
}

export type Outcome = { ok: true; response?: EditResponse } | { ok: false; message: string; violations?: Violation[] };

const HEAD_POLL_MS = 10_000;
const TOAST_MS = 8_000;

export function violationText(violations: Violation[]): string {
  if (violations.length === 0) return "This change does not fit.";
  const first = violations[0].message;
  return violations.length > 1 ? `${first} (and ${violations.length - 1} more)` : first;
}

export function useEditor(backend: EditBackend | null, initial: Itinerary | null) {
  const [itinerary, setItinerary] = useState<Itinerary | null>(initial);
  const [busy, setBusy] = useState(false);
  const [diff, setDiff] = useState<DiffState | null>(null);
  const [drawer, setDrawer] = useState<DrawerState | null>(null);
  const [toast, setToast] = useState<Toast | null>(null);
  const [conflict, setConflict] = useState(false);
  const [redo, setRedo] = useState<number[]>([]);
  const toastTimer = useRef<number | undefined>(undefined);
  const current = useRef(itinerary);
  current.current = itinerary;

  // A new plan resets everything.
  useEffect(() => {
    setItinerary(initial);
    setDiff(null);
    setDrawer(null);
    setToast(null);
    setConflict(false);
    setRedo([]);
  }, [initial]);

  const say = useCallback((text: string, tone: Toast["tone"] = "info", undo = false) => {
    window.clearTimeout(toastTimer.current);
    setToast({ id: Date.now(), text, tone, undo });
    toastTimer.current = window.setTimeout(() => setToast(null), tone === "error" ? TOAST_MS * 1.5 : TOAST_MS);
  }, []);

  const dismissToast = useCallback(() => {
    window.clearTimeout(toastTimer.current);
    setToast(null);
  }, []);

  useEffect(() => () => window.clearTimeout(toastTimer.current), []);

  /** Turn thrown errors into the conflict banner or an error toast. */
  const fail = useCallback(
    (e: unknown): Outcome => {
      if (e instanceof ConflictError) {
        setConflict(true);
        return { ok: false, message: "Someone changed this plan. Refresh to load it." };
      }
      const message = e instanceof PlannerError ? e.message : "Something went wrong in the page.";
      say(message, "error");
      return { ok: false, message };
    },
    [say],
  );

  /** Show a new head; keep the diff baseline if one is open, else start one from `before`. */
  const adopt = useCallback((next: Itinerary, before: Itinerary, showDiff: boolean) => {
    current.current = next; // at once, so an edit sent right after this one carries the new base_version
    setItinerary(next);
    setRedo([]);
    setDiff((open) => {
      if (open) return open;
      return showDiff && changedDays(before, next).size > 0 ? { baseVersion: before.version, before } : null;
    });
  }, []);

  const commit = useCallback(
    async (op: EditOp, options: { showDiff?: boolean } = {}): Promise<Outcome> => {
      const it = current.current;
      if (!backend || !it) return { ok: false, message: "No plan loaded." };
      setBusy(true);
      try {
        const response = await backend.edit(it.itinerary_id, { ...op, base_version: it.version, commit: true });
        if (response.status === "infeasible") {
          return { ok: false, message: violationText(response.violations), violations: response.violations };
        }
        adopt(response.itinerary, it, options.showDiff ?? true);
        return { ok: true, response };
      } catch (e) {
        return fail(e);
      } finally {
        setBusy(false);
      }
    },
    [backend, adopt, fail],
  );

  /** commit:false: nothing is stored. Errors other than a conflict are returned, not toasted. */
  const preview = useCallback(
    async (op: EditOp): Promise<Outcome> => {
      const it = current.current;
      if (!backend || !it) return { ok: false, message: "No plan loaded." };
      try {
        const response = await backend.edit(it.itinerary_id, { ...op, base_version: it.version, commit: false });
        if (response.status === "infeasible") {
          return { ok: false, message: violationText(response.violations), violations: response.violations };
        }
        return { ok: true, response };
      } catch (e) {
        if (e instanceof ConflictError) setConflict(true);
        return { ok: false, message: e instanceof Error ? e.message : "Could not check this move." };
      }
    },
    [backend],
  );

  const remove = useCallback(
    async (visit: Visit, reason?: RemoveReason) => {
      const day = dayOfVisit(current.current, visit.poi_id) ?? 1;
      const index = current.current?.days.find((d) => d.day === day)?.visits.findIndex((v) => v.poi_id === visit.poi_id) ?? 0;
      const result = await commit({ op: "remove_stop", day, poi_id: visit.poi_id, reason, suggest: 5 });
      if (!result.ok || !result.response) return result;
      say(`Removed ${visit.name}.`, "info", true);
      setDrawer({ title: `Instead of ${visit.name}, try`, day, index, items: result.response.suggestions, loading: false, problems: {} });
      return result;
    },
    [commit, say],
  );

  const openGap = useCallback(
    async (day: number, index: number, title: string) => {
      const it = current.current;
      if (!backend || !it) return;
      setDrawer({ title, day, index, items: [], loading: true, problems: {} });
      try {
        const items = await backend.suggestions(it.itinerary_id, day, index);
        setDrawer((d) => (d && d.day === day && d.index === index ? { ...d, items, loading: false } : d));
      } catch (e) {
        setDrawer(null);
        fail(e);
      }
    },
    [backend, fail],
  );

  const addSuggestion = useCallback(
    async (s: Suggestion) => {
      const result = await commit({ op: "insert_stop", day: s.slot.day, poi_id: s.poi_id, position: "index", index: s.slot.index });
      if (result.ok) {
        setDrawer(null);
        say(`Added ${s.name} to day ${s.slot.day}.`);
      } else {
        setDrawer((d) => (d ? { ...d, problems: { ...d.problems, [s.poi_id]: result.message } } : d));
      }
      return result;
    },
    [commit, say],
  );

  const hideSuggestion = useCallback((poiId: string) => {
    setDrawer((d) => (d ? { ...d, items: d.items.filter((s) => s.poi_id !== poiId) } : d));
  }, []);

  const closeDrawer = useCallback(() => setDrawer(null), []);

  const undo = useCallback(async () => {
    const it = current.current;
    if (!backend || !it) return;
    setBusy(true);
    dismissToast();
    try {
      const next = await backend.undo(it.itinerary_id, it.version);
      setItinerary(next);
      setRedo((stack) => [...stack, it.version]);
      setDiff(null);
      setDrawer(null);
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }, [backend, dismissToast, fail]);

  const redoLast = useCallback(async () => {
    const it = current.current;
    const target = redo[redo.length - 1];
    if (!backend || !it || target === undefined) return;
    setBusy(true);
    try {
      const next = await backend.restore(it.itinerary_id, target, it.version);
      setItinerary(next);
      setRedo((stack) => stack.slice(0, -1));
      setDiff(null);
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }, [backend, redo, fail]);

  const restore = useCallback(
    async (version: number) => {
      const it = current.current;
      if (!backend || !it) return false;
      setBusy(true);
      try {
        const next = await backend.restore(it.itinerary_id, version, it.version);
        setItinerary(next);
        setRedo([]);
        setDiff(null);
        setDrawer(null);
        return true;
      } catch (e) {
        fail(e);
        return false;
      } finally {
        setBusy(false);
      }
    },
    [backend, fail],
  );

  /** Apply a monitor proposal as a new version (source "monitor") and show its diff. */
  const acceptProposal = useCallback(
    async (proposalId: string): Promise<Outcome> => {
      const it = current.current;
      if (!backend || !it) return { ok: false, message: "No plan loaded." };
      setBusy(true);
      try {
        const next = await backend.acceptProposal(proposalId, it.version);
        adopt(next, it, true);
        setDrawer(null);
        return { ok: true };
      } catch (e) {
        return fail(e);
      } finally {
        setBusy(false);
      }
    },
    [backend, adopt, fail],
  );

  /** Keep: accept the change and drop the old route. Revert: restore the version the diff started from. */
  const keep = useCallback(() => setDiff(null), []);
  const revert = useCallback(async () => {
    if (!diff) return;
    if (await restore(diff.baseVersion)) say("Reverted the change.");
  }, [diff, restore, say]);

  const refresh = useCallback(async () => {
    const it = current.current;
    if (!backend || !it) return;
    try {
      const next = await backend.itinerary(it.itinerary_id);
      setItinerary(next);
      setConflict(false);
      setDiff(null);
      setDrawer(null);
      setRedo([]);
    } catch (e) {
      fail(e);
    }
  }, [backend, fail]);

  // Cheap polling: someone else (or another tab) saved a newer version.
  useEffect(() => {
    if (!backend || !itinerary) return;
    const timer = window.setInterval(async () => {
      const it = current.current;
      if (!it) return;
      try {
        const head = await backend.head(it.itinerary_id);
        if (head.version > it.version) setConflict(true);
      } catch {
        // the next edit reports real problems
      }
    }, HEAD_POLL_MS);
    return () => window.clearInterval(timer);
  }, [backend, itinerary?.itinerary_id]); // eslint-disable-line react-hooks/exhaustive-deps

  return {
    itinerary,
    busy,
    diff,
    drawer,
    toast,
    conflict,
    canRedo: redo.length > 0,
    commit,
    preview,
    remove,
    openGap,
    addSuggestion,
    hideSuggestion,
    closeDrawer,
    undo,
    redo: redoLast,
    restore,
    acceptProposal,
    keep,
    revert,
    refresh,
    say,
    dismissToast,
    checkConflict: () => setConflict(true),
  };
}

export type Editor = ReturnType<typeof useEditor>;

export function dayOfVisit(itinerary: Itinerary | null, poiId: string): number | undefined {
  return itinerary?.days.find((d) => d.visits.some((v) => v.poi_id === poiId))?.day;
}
