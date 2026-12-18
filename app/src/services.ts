// Backends for the whole app, chosen once at start. ?mock=1 answers everything offline: MockBackend (plans, edits,
// proposals), MockRuntime (v2 endpoints) and MockGroupApi (group trips). Otherwise the real API on API_URL.
// `runtime` and `groups` are module constants, so hooks that take them see a stable object.
import { PlannerError, getPaceProfiles, httpBackend, listRegions, planTrip, type EditBackend } from "@shared/api";
import { bundledPaceProfiles, mockProfilePlan } from "@shared/profile";
import { MOCK_REGIONS } from "@shared/mockRegions";
import { groupApi } from "@shared/groups";
import { MOCK_PLAN, MockBackend, mockRequested } from "@shared/mock";
import { MockGroupApi, type GroupApi } from "@shared/mockGroups";
import { MockRuntime } from "@shared/mockRuntime";
import { httpRuntime, type RuntimeApi } from "@shared/runtimeApi";
import type { Itinerary, PaceProfiles, PlanRequest, PlanResponse, RegionInfo } from "@shared/types";

export const IS_MOCK = mockRequested();

/** How long a mock plan "takes", so the progress screen is seen (the real planner can take up to a minute). */
export const MOCK_PLAN_MS = 2500;

function isoAddDays(iso: string, days: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

function deviceToday(): string {
  const t = new Date();
  return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
}

/** Mock mode: the example plan is dated November 2026, so it is moved to start on `start` (the date the person
 * picked, or tomorrow before any plan). Otherwise it would already be over and read-only. */
function exampleFrom(start: string): Itinerary {
  const it = JSON.parse(JSON.stringify(MOCK_PLAN.itinerary)) as Itinerary;
  it.days.forEach((day, i) => (day.date = isoAddDays(start, i)));
  return it;
}

/** Mock mode keeps nothing on a server, so the start date of the last mock plan is remembered on this device: a
 * reload then rebuilds the same dated example (edits made before the reload are not kept). */
const MOCK_START_KEY = "orbis.mock.start";

function rememberedMockStart(): string | null {
  try {
    const value = localStorage.getItem(MOCK_START_KEY);
    return value && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : null;
  } catch {
    return null; // storage blocked: start from tomorrow
  }
}

function rememberMockStart(start: string): void {
  try {
    localStorage.setItem(MOCK_START_KEY, start);
  } catch {
    // storage blocked: a reload starts from tomorrow
  }
}

let mockBackend: MockBackend | null = IS_MOCK ? new MockBackend(exampleFrom(rememberedMockStart() ?? isoAddDays(deviceToday(), 1))) : null;

declare global {
  interface Window {
    /** Mock mode only: demo and test hooks. */
    orbisDemo?: { remoteEdit(): void };
  }
}

if (IS_MOCK) {
  // Another device edits the plan, so this page's next edit gets a 409 (the conflict dialog).
  window.orbisDemo = { remoteEdit: () => mockBackend?.simulateRemoteEdit() };
}

export const runtime: RuntimeApi = IS_MOCK
  ? new MockRuntime(() => mockBackend as MockBackend, { placesPaused: new URLSearchParams(window.location.search).get("places") === "paused" })
  : httpRuntime;
const mockGroups = IS_MOCK ? new MockGroupApi() : null;
/** Mock mode: code of a demo group trip ("Anna" organises it) that any page can join. */
export const DEMO_GROUP_CODE: string | null = mockGroups ? mockGroups.seedDemoTrip(isoAddDays(deviceToday(), 7)) : null;
export const groups: GroupApi = mockGroups ?? groupApi;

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

/** POST /api/plan, or the Munnar example in mock mode (only the start date is used there). */
export async function plan(request: PlanRequest, signal?: AbortSignal): Promise<PlanResponse> {
  if (!IS_MOCK) return planTrip(request, signal);
  await abortableWait(MOCK_PLAN_MS, signal);
  mockBackend = new MockBackend(mockProfilePlan(exampleFrom(request.preferences.start_date), request.profile));
  rememberMockStart(request.preferences.start_date);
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

/** GET /api/regions (spec 16), or the counts from the real data runs in mock mode. */
export async function regions(): Promise<RegionInfo[]> {
  if (IS_MOCK) return MOCK_REGIONS;
  return listRegions();
}

/** GET /api/plan/pace-profiles; the bundled calibration when the backend does not have the route or is offline. */
export async function paceProfiles(): Promise<PaceProfiles> {
  if (IS_MOCK) return bundledPaceProfiles();
  try {
    return await getPaceProfiles();
  } catch {
    return bundledPaceProfiles();
  }
}
