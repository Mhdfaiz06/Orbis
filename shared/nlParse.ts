// Rule-based plain-language parse (docs/API_V2.md section 7) used by the mock (`source: "rules"`). Pure, no I/O.
// It fills only what the sentence states; anything it decides on its own is listed in `assumptions`, and required
// fields it could not find are listed in `missing`. It never invents a place or a date.
import type { NlParseResult, Preferences } from "./types";

export const MAX_TEXT = 600;

/** Required to plan; reported in `missing` when the sentence does not give them. */
export const REQUIRED_FIELDS: (keyof Preferences)[] = ["destination", "start_date", "number_of_days", "budget", "group_size"];

/** Kerala destinations the parser recognises: alias -> name as shown. */
const DESTINATIONS: [RegExp, string][] = [
  [/\bmunnar\b/i, "Munnar"],
  [/\b(alappuzha|alleppey)\b/i, "Alappuzha"],
  [/\b(kochi|cochin|fort kochi)\b/i, "Kochi"],
  [/\bthekkady\b/i, "Thekkady"],
  [/\bwayanad\b/i, "Wayanad"],
  [/\bvarkala\b/i, "Varkala"],
  [/\bkovalam\b/i, "Kovalam"],
  [/\b(thiruvananthapuram|trivandrum)\b/i, "Thiruvananthapuram"],
  [/\bkumarakom\b/i, "Kumarakom"],
  [/\bvagamon\b/i, "Vagamon"],
];

/** Interest words, reported in the order they appear in the sentence. */
const INTERESTS: [RegExp, string][] = [
  [/\btea\b/i, "tea"],
  [/\bwaterfalls?\b/i, "waterfalls"],
  [/\b(wildlife|animals|elephants?|safari)\b/i, "wildlife"],
  [/\b(nature|greenery|hills?|mountains?)\b/i, "nature"],
  [/\b(heritage|history|historical|forts?|palaces?)\b/i, "heritage"],
  [/\bmuseums?\b/i, "museum"],
  [/\b(temples?|church(es)?|mosques?|religious|pilgrimage)\b/i, "religious"],
  [/\b(viewpoints?|views|sunrise|sunset)\b/i, "viewpoint"],
  [/\b(trek|trekking|hike|hiking|adventure|rafting)\b/i, "adventure"],
  [/\bbeach(es)?\b/i, "beach"],
  [/\b(backwaters?|houseboats?)\b/i, "backwaters"],
  [/\b(shopping|markets?)\b/i, "shopping"],
  [/\bspices?\b/i, "spices"],
];

const WORD_NUMBERS: Record<string, number> = {
  one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12,
};
const NUM = "(\\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)";
const toNumber = (token: string): number => WORD_NUMBERS[token.toLowerCase()] ?? Number(token);

const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
const MONTH = "(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)";

const pad = (n: number) => String(n).padStart(2, "0");

function validDate(year: number, month: number, day: number): boolean {
  const d = new Date(Date.UTC(year, month - 1, day));
  return d.getUTCFullYear() === year && d.getUTCMonth() === month - 1 && d.getUTCDate() === day;
}

/** YYYY-MM-DD from the sentence, the year added (and said so) when missing: this year, or next year if the date
 * has already passed. `today` is YYYY-MM-DD. */
function findDate(text: string, today: string, assumptions: string[]): string | undefined {
  const iso = text.match(/\b(20\d\d)-(\d\d)-(\d\d)\b/);
  if (iso && validDate(+iso[1], +iso[2], +iso[3])) return `${iso[1]}-${iso[2]}-${iso[3]}`;

  let day: number | undefined;
  let month: number | undefined;
  let year: number | undefined;
  const dayFirst = text.match(new RegExp(`\\b(\\d{1,2})(?:st|nd|rd|th)?(?:\\s+of)?\\s+${MONTH}\\b(?:,?\\s+(20\\d\\d))?`, "i"));
  const monthFirst = text.match(new RegExp(`\\b${MONTH}\\s+(\\d{1,2})(?:st|nd|rd|th)?\\b(?:,?\\s+(20\\d\\d))?`, "i"));

  if (dayFirst) {
    day = +dayFirst[1];
    month = MONTHS.indexOf(dayFirst[2].slice(0, 3).toLowerCase()) + 1;
    year = dayFirst[3] ? +dayFirst[3] : undefined;
  } else if (monthFirst) {
    month = MONTHS.indexOf(monthFirst[1].slice(0, 3).toLowerCase()) + 1;
    day = +monthFirst[2];
    year = monthFirst[3] ? +monthFirst[3] : undefined;
  }

  if (day === undefined || month === undefined || month < 1) return undefined;

  if (year === undefined) {
    const thisYear = +today.slice(0, 4);
    year = `${thisYear}-${pad(month)}-${pad(day)}` < today ? thisYear + 1 : thisYear;
    assumptions.push(`Year taken as ${year}`);
  }

  return validDate(year, month, day) ? `${year}-${pad(month)}-${pad(day)}` : undefined;
}

function findDays(text: string, assumptions: string[]): number | undefined {
  const days = text.match(new RegExp(`\\b${NUM}[\\s-]*days?\\b`, "i"));
  if (days) return toNumber(days[1]);

  const nights = text.match(new RegExp(`\\b${NUM}[\\s-]*nights?\\b`, "i"));
  if (nights) {
    const n = toNumber(nights[1]);
    assumptions.push(`${n} night${n === 1 ? "" : "s"} taken as ${n + 1} days`);
    return n + 1;
  }

  if (/\bweekend\b/i.test(text)) {
    assumptions.push("A weekend taken as 2 days");
    return 2;
  }

  return undefined;
}

function findBudget(text: string, assumptions: string[]): { budget?: number; currency?: string } {
  const scale = (unit: string | undefined) =>
    !unit ? 1 : /^k$|thousand/i.test(unit) ? 1000 : /lakh|lac/i.test(unit) ? 100000 : 1;
  const amount = "(\\d[\\d,]*(?:\\.\\d+)?)\\s*(k\\b|thousand|lakhs?|lacs?)?";
  const symbol = text.match(new RegExp(`(₹|\\brs\\.?|\\binr)\\s*${amount}`, "i"));
  const word = text.match(new RegExp(`${amount}\\s*(rupees|inr|rs)\\b`, "i"));
  const plain = text.match(new RegExp(`\\bbudget(?:\\s+(?:of|is|around|about|under|upto|up to))?\\s*:?\\s*${amount}`, "i"));
  const value = (m: RegExpMatchArray, at: number) => Math.round(Number(m[at].replace(/,/g, "")) * scale(m[at + 1]));

  if (symbol) return { budget: value(symbol, 2), currency: "INR" };
  if (word) return { budget: value(word, 1), currency: "INR" };

  if (plain) {
    assumptions.push("Budget taken as rupees");
    return { budget: value(plain, 1) };
  }

  return {};
}

function findGroupSize(text: string, assumptions: string[]): number | undefined {
  const people = text.match(new RegExp(`\\b${NUM}\\s+(people|persons|adults|travell?ers|of us|members)\\b`, "i"));
  if (people) return toNumber(people[1]);

  const family = text.match(new RegExp(`\\b(?:family|group) of ${NUM}\\b`, "i")) ?? text.match(new RegExp(`\\bwe are ${NUM}\\b`, "i"));
  if (family) return toNumber(family[1]);

  const friends = text.match(new RegExp(`\\bwith ${NUM} friends?\\b`, "i"));
  if (friends) {
    const n = toNumber(friends[1]);
    assumptions.push(`${n} friend${n === 1 ? "" : "s"} plus you taken as ${n + 1} people`);
    return n + 1;
  }

  if (/\b(solo|alone|by myself|on my own)\b/i.test(text)) return 1;
  if (/\b(couple|honeymoon|my wife|my husband|my partner)\b/i.test(text)) return 2;
  return undefined;
}

function to24h(hour: string, minute: string | undefined, half: string): string | undefined {
  let h = Number(hour);
  if (h < 1 || h > 12) return undefined;
  if (half.toLowerCase() === "pm" && h !== 12) h += 12;
  if (half.toLowerCase() === "am" && h === 12) h = 0;
  return `${pad(h)}:${minute ?? "00"}`;
}

/** Parse a sentence into planner preferences. `today` is YYYY-MM-DD (used only to add a missing year). */
export function parseTripText(input: string, today: string): NlParseResult {
  const assumptions: string[] = [];
  let text = input.trim();

  if (text.length > MAX_TEXT) {
    text = text.slice(0, MAX_TEXT);
    assumptions.push(`Only the first ${MAX_TEXT} characters were read`);
  }

  const preferences: Partial<Preferences> = {};
  const destination = DESTINATIONS.find(([re]) => re.test(text));
  if (destination) preferences.destination = destination[1];

  const date = findDate(text, today, assumptions);
  if (date) preferences.start_date = date;

  const days = findDays(text, assumptions);
  if (days !== undefined) preferences.number_of_days = days;

  const { budget, currency } = findBudget(text, assumptions);
  if (budget !== undefined) preferences.budget = budget;
  if (currency) preferences.currency = currency;

  const interests = INTERESTS.map(([re, name]) => ({ name, at: text.search(re) }))
    .filter((i) => i.at >= 0)
    .sort((a, b) => a.at - b.at)
    .map((i) => i.name);
  if (interests.length) preferences.interests = [...new Set(interests)];

  const group = findGroupSize(text, assumptions);
  if (group !== undefined) preferences.group_size = group;

  if (/\b(wheelchair|limited mobility|elderly|senior citizens?|disabled|can'?t walk much)\b/i.test(text)) {
    preferences.accessibility_required = true;
  }

  if (/\b(on foot|walking|walk everywhere)\b/i.test(text)) preferences.travel_mode = "walking";
  else if (/\b(by car|drive|driving|cab|taxi)\b/i.test(text) && !/\bno long drives?\b/i.test(text)) preferences.travel_mode = "driving";

  const hours = text.match(/\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\s*(?:to|-|–|till|until)\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b/i);
  if (hours) {
    const start = to24h(hours[1], hours[2], hours[3]);
    const end = to24h(hours[4], hours[5], hours[6]);
    if (start && end && start < end) {
      preferences.daily_start_time = start;
      preferences.daily_end_time = end;
    }
  }

  const missing = REQUIRED_FIELDS.filter((f) => preferences[f] === undefined);
  return { preferences, missing, assumptions, source: "rules" };
}
