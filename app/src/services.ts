// Backends for the whole app, chosen once at start. ?mock=1 answers everything offline: MockBackend (plans, edits,
// proposals), MockRuntime (v2 endpoints) and MockGroupApi (group trips). Otherwise the real API on API_URL.
// `runtime` and `groups` are module constants, so hooks that take them see a stable object.
import { PlannerError, httpBackend, planTrip, type EditBackend } from "@shared/api";
import { groupApi } from "@shared/groups";
import { MOCK_PLAN, MockBackend, mockRequested } from "@shared/mock";
import { MockGroupApi, type GroupApi } from "@shared/mockGroups";
import { MockRuntime } from "@shared/mockRuntime";
import { httpRuntime, type RuntimeApi } from "@shared/runtimeApi";
import type { Itinerary, PlanRequest, PlanResponse } from "@shared/types";

export const IS_MOCK = mockRequested();

/** How long a mock plan "takes", so the progress screen is seen (the real planner can take up to a minute). */
export const MOCK_PLAN_MS = 2500;

let mockBackend: MockBackend | null = IS_MOCK ? new MockBackend(MOCK_PLAN.itinerary) : null;

export const runtime: RuntimeApi = IS_MOCK ? new MockRuntime(() => mockBackend as MockBackend) : httpRuntime;
export const groups: GroupApi = IS_MOCK ? new MockGroupApi() : groupApi;

/** The backend for the current plan (a new MockBackend per mock plan). */
export function currentBackend(): EditBackend {
  return mockBackend ?? httpBackend;
}

function abortableWait(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const abort = () => {
      window.clearTimeout(timer);
      reject(new DOMException("Planning was cancelled.", "AbortError"));
    };
    const timer = window.setTimeout(() => {
      signal?.removeEventListener("abort", abort);
      resolve();
    }, ms);
    if (signal?.aborted) abort();
    else signal?.addEventListener("abort", abort, { once: true });
  });
}

/** POST /api/plan, or the Munnar example in mock mode (the form values are not used there). */
export async function plan(request: PlanRequest, signal?: AbortSignal): Promise<PlanResponse> {
  if (!IS_MOCK) return planTrip(request, signal);
  await abortableWait(MOCK_PLAN_MS, signal);
  mockBackend = new MockBackend(MOCK_PLAN.itinerary);
  return { ...MOCK_PLAN, itinerary: mockBackend.current() };
}

/** A group plan becomes the current plan (in mock mode its own MockBackend, so it can be edited). */
export function adoptItinerary(itinerary: Itinerary): Itinerary {
  if (!IS_MOCK) return itinerary;
  mockBackend = new MockBackend(itinerary);
  return mockBackend.current();
}

/** GET /api/itineraries/{id}. In mock mode only the example plan exists, so any other id is "not on the server". */
export async function loadItinerary(id: string): Promise<Itinerary> {
  if (IS_MOCK) {
    const head = (mockBackend as MockBackend).current();
    if (head.itinerary_id !== id) throw new PlannerError("This plan is no longer on the server.", "data");
    return head;
  }
  return httpBackend.itinerary(id);
}
