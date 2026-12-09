// Edits from the Itinerary screen go through the shared editor (shared/editor/useEditor.ts), which already knows the
// rules (base_version, 409 conflicts, infeasible answers). This adds the app's feedback: an Undo snackbar on success,
// the reason when a change does not fit. Thrown errors are already shown by the editor.
import type { Editor } from "@shared/editor/useEditor";
import type { EditOp, Itinerary } from "@shared/types";

export async function runEdit(editor: Editor, op: EditOp, done: string): Promise<boolean> {
  const result = await editor.commit(op);
  if (result.ok) {
    editor.say(done, "info", true);
    return true;
  }
  if (result.violations) editor.say(result.message, "error");
  return false;
}

export function moveWithinDay(editor: Editor, day: number, poiId: string, name: string, toIndex: number) {
  return runEdit(editor, { op: "move_stop", day, poi_id: poiId, to_day: day, to_index: toIndex }, `Moved ${name} to stop ${toIndex + 1}.`);
}

export function moveToDay(editor: Editor, itinerary: Itinerary, day: number, poiId: string, name: string, toDay: number) {
  const target = itinerary.days.find((d) => d.day === toDay);
  return runEdit(editor, { op: "move_stop", day, poi_id: poiId, to_day: toDay, to_index: target ? target.visits.length : 0 }, `Moved ${name} to day ${toDay}.`);
}

export function setDuration(editor: Editor, day: number, poiId: string, name: string, minutes: number) {
  return runEdit(editor, { op: "set_duration", day, poi_id: poiId, minutes }, `${name}: stay changed.`);
}

/** A trip whose last day is before today can be looked at but not changed. */
export function isPastTrip(itinerary: Itinerary, today: string): boolean {
  const last = itinerary.days[itinerary.days.length - 1]?.date;
  return !!last && last < today;
}

/** The day to show first: today's day during the trip, else day 1. */
export function initialDay(itinerary: Itinerary, today: string): number {
  return itinerary.days.find((d) => d.date === today)?.day ?? itinerary.days[0]?.day ?? 1;
}

export const DURATIONS = [15, 30, 45, 60, 75, 90, 120, 150, 180, 240];
