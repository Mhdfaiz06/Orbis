// Light or dark (app/design.md 1.5): chosen on the Profile screen, remembered on this device, applied to <html> as
// data-theme before the first paint. Light is the default; storage may be unavailable, which keeps light.
export type Theme = "light" | "dark";

const KEY = "orbis.theme";

export function savedTheme(): Theme {
  try {
    return localStorage.getItem(KEY) === "dark" ? "dark" : "light";
  } catch {
    return "light";
  }
}

export function applyTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme;
  try {
    localStorage.setItem(KEY, theme);
  } catch {
    // private window or blocked storage: the choice lasts until the page closes
  }
}
