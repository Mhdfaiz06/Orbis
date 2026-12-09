// When the intro shows (docs/webapp/2_DESIGN.md section 5). Pure functions over storage and the URL, so the rules are
// easy to port. Storage can be blocked (private mode): then the splash shows at most once per page and the welcome
// page is skipped, so nothing ever blocks the app.
export const SPLASH_KEY = "orbis.splash.seen"; // sessionStorage: the splash played in this browser session
export const ONBOARDED_KEY = "orbis.onboarded"; // localStorage: welcome or "How it works" finished once

type Store = Pick<Storage, "getItem" | "setItem">;

function read(store: () => Store | undefined, key: string): string | null | "blocked" {
  try {
    const s = store();
    return s ? s.getItem(key) : "blocked";
  } catch {
    return "blocked";
  }
}

function write(store: () => Store | undefined, key: string, value: string): void {
  try {
    store()?.setItem(key, value);
  } catch {
    /* blocked: nothing to remember */
  }
}

const session = () => globalThis.sessionStorage;
const local = () => globalThis.localStorage;

/** A link that should open straight away: demo mode, a group invite, or a route other than the Plan tab. */
export function isDeepLink(search: string, hash: string): boolean {
  const params = new URLSearchParams(search);
  if (params.has("trip")) return true;
  const route = hash.replace(/^#\/?/, "").split(/[/?]/)[0];
  return route !== "" && route !== "plan" && route !== "welcome";
}

export function onboarded(): boolean {
  const value = read(local, ONBOARDED_KEY);
  return value === "blocked" || value === "1";
}

export function markOnboarded(): void {
  write(local, ONBOARDED_KEY, "1");
}

/** Installed app opened from the home screen icon. */
function standalone(): boolean {
  try {
    return globalThis.matchMedia?.("(display-mode: standalone)").matches ?? false;
  } catch {
    return false;
  }
}

/** The splash: once per browser session; not for a returning user opening the installed app; never over a deep link. */
export function shouldShowSplash(search: string, hash: string): boolean {
  if (isDeepLink(search, hash)) return false;
  if (standalone() && onboarded()) return false;
  const seen = read(session, SPLASH_KEY);
  return seen !== "1" && seen !== "blocked";
}

export function markSplashSeen(): void {
  write(session, SPLASH_KEY, "1");
}

/** The welcome page: first visit ever, opened on the Plan tab, not in demo mode, not from an invite. */
export function shouldShowWelcome(search: string, hash: string, mock: boolean): boolean {
  if (mock || isDeepLink(search, hash)) return false;
  return !onboarded();
}

export function prefersReducedMotion(): boolean {
  try {
    return globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
  } catch {
    return false;
  }
}
