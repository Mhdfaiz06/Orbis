// One backend and one runtime client for the whole app, chosen once at start: ?mock=1 answers everything offline
// (MockBackend for plans and edits, MockRuntime for the v2 endpoints); otherwise the real API. Module constants, so
// hooks that take them (useCapabilities) see a stable object.
import { httpBackend, type EditBackend } from "@shared/api";
import { MOCK_PLAN, MockBackend, mockRequested } from "@shared/mock";
import { MockRuntime } from "@shared/mockRuntime";
import { httpRuntime, type RuntimeApi } from "@shared/runtimeApi";

export const IS_MOCK = mockRequested();

const mockBackend = IS_MOCK ? new MockBackend(MOCK_PLAN.itinerary) : null;

export const backend: EditBackend = mockBackend ?? httpBackend;
export const runtime: RuntimeApi = mockBackend ? new MockRuntime(() => mockBackend) : httpRuntime;
