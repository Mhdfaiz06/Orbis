// Interest catalogue (spec 16 section 2.4): the same list as backend/app/scheduling/interests.py.
// tests/backend/test_interests_catalogue.py checks that the keys, labels and flags agree, and
// tests/fixtures/interest_vectors.json holds allocation cases both sides must get right.

export interface InterestDef {
  key: string;
  label: string;
  icon: string;
  /** matched by name only (no tag in the data yet): the app marks it "estimated" */
  estimated: boolean;
  /** false: no data behind it yet, so the wizard does not offer it */
  available: boolean;
}

export const INTERESTS: InterestDef[] = [
  { key: "nature", label: "Nature", icon: "leaf", estimated: false, available: true },
  { key: "tea", label: "Tea & plantations", icon: "cup", estimated: true, available: true },
  { key: "viewpoints", label: "Viewpoints", icon: "binoculars", estimated: false, available: true },
  { key: "waterfalls", label: "Waterfalls", icon: "drop", estimated: true, available: true },
  { key: "historic", label: "Historic & heritage", icon: "columns", estimated: false, available: true },
  { key: "devotional", label: "Devotional", icon: "lamp", estimated: false, available: true },
  { key: "wildlife", label: "Wildlife", icon: "paw", estimated: false, available: true },
  { key: "adventure", label: "Adventure", icon: "mountain", estimated: false, available: true },
  { key: "beaches", label: "Beaches", icon: "wave", estimated: true, available: true },
  { key: "backwaters", label: "Backwaters", icon: "boat", estimated: true, available: true },
  { key: "museums", label: "Museums", icon: "frame", estimated: false, available: true },
  { key: "food_markets", label: "Food & markets", icon: "basket", estimated: false, available: true },
  { key: "spices", label: "Spices", icon: "pepper", estimated: true, available: true },
  { key: "festivals", label: "Festivals & events", icon: "star", estimated: true, available: false },
];

export const INTEREST_BY_KEY: Record<string, InterestDef> = Object.fromEntries(INTERESTS.map((i) => [i.key, i]));

export type Weights = Record<string, number>;

/** Named stops of the intensity slider (spec 15 step 4). */
export const INTENSITY_STOPS: { value: number; label: string }[] = [
  { value: 0, label: "Off" },
  { value: 25, label: "A little" },
  { value: 50, label: "Balanced" },
  { value: 75, label: "Mostly" },
  { value: 100, label: "Only this" },
];

export function shares(weights: Weights): Record<string, number> {
  const entries = Object.entries(weights).filter(([, w]) => w > 0);
  const total = entries.reduce((s, [, w]) => s + w, 0);
  if (total <= 0) return {};
  return Object.fromEntries(entries.map(([k, w]) => [k, w / total]));
}

function catalogueOrder(keys: string[]): string[] {
  const known = INTERESTS.map((i) => i.key).filter((k) => keys.includes(k));
  const unknown = keys.filter((k) => !INTEREST_BY_KEY[k]).sort();
  return [...known, ...unknown];
}

/** Stops per interest for `n` stops: the same rules as scheduling/profile.py allocate(). */
export function allocate(weights: Weights, n: number, available?: string[]): Record<string, number> {
  const s = shares(weights);
  const order = catalogueOrder(Object.keys(s));
  if (order.length === 0 || n <= 0) return Object.fromEntries(order.map((k) => [k, 0]));
  const raw: Record<string, number> = {};
  const out: Record<string, number> = {};
  for (const k of order) {
    raw[k] = s[k] * n;
    out[k] = Math.floor(raw[k] + 1e-9);
  }
  let left = n - order.reduce((a, k) => a + out[k], 0);
  const byRemainder = [...order].sort((a, b) => {
    const d = raw[b] - out[b] - (raw[a] - out[a]);
    return Math.abs(d) > 1e-9 ? d : order.indexOf(a) - order.indexOf(b);
  });
  for (const k of byRemainder) {
    if (left <= 0) break;
    out[k] += 1;
    left -= 1;
  }
  const can = new Set(available ?? order);
  for (const k of order) {
    if (out[k] === 0 && weights[k] >= 30 && can.has(k)) {
      let donor = order[0];
      for (const d of order) if (out[d] > out[donor]) donor = d;
      if (out[donor] > 1) {
        out[donor] -= 1;
        out[k] = 1;
      }
    }
  }
  return out;
}

/** Interests at 100: "only these". */
export function onlyKeys(weights: Weights): string[] {
  return Object.entries(weights).filter(([, w]) => w >= 100).map(([k]) => k);
}

export interface MixPart {
  key: string;
  label: string;
  stops: number;
  share: number;
  estimated?: boolean;
}

/** "About 7 of 10 stops will be nature, 3 historic." from a mix (the plan's or the allocation's). */
export function mixSentence(parts: MixPart[], future = true): string {
  const counted = parts.filter((p) => p.stops > 0);
  const total = counted.reduce((s, p) => s + p.stops, 0);
  if (total === 0) return "No stops yet.";
  const [first, ...rest] = counted;
  const name = (p: MixPart) => p.label.toLowerCase();
  const tail = rest.map((p) => `${p.stops} ${name(p)}`);
  const verb = future ? "will be" : "are";
  return `About ${first.stops} of ${total} stops ${verb} ${name(first)}${tail.length ? ", " + tail.join(", ") : ""}.`;
}

/** The allocation as mix parts, for the Mix bar before a plan exists. */
export function allocationMix(weights: Weights, n: number): MixPart[] {
  const a = allocate(weights, n);
  return catalogueOrder(Object.keys(a)).map((k) => ({
    key: k,
    label: INTEREST_BY_KEY[k]?.label ?? k,
    stops: a[k],
    share: n > 0 ? a[k] / n : 0,
    estimated: INTEREST_BY_KEY[k]?.estimated,
  }));
}
