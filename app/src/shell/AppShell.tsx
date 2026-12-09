import type { ReactNode } from "react";
import { LogoMark } from "../ui/Brand";
import { OfflineIcon, TabIcon } from "./icons";
import { hrefFor, type TabDef, type TabId } from "./routes";

interface Props {
  tabs: TabDef[];
  active: TabId;
  online: boolean;
  /** Simulation mode: an orange line under the top bar on every tab. */
  simulation: boolean;
  /** ?mock=1: a small "Demo" badge in the top bar. */
  demo: boolean;
  /** The Live | Simulation toggle (null when the server has no mode switch). */
  modeControl: ReactNode;
  /** Shown under the top bar (the mode warning). */
  banner: ReactNode;
  /** Tabs with something new (an orange dot above the icon). */
  badges?: Partial<Record<TabId, boolean>>;
  children: ReactNode;
}

/** Top bar, banners, content, and the tab bar (bottom on phones, a left rail from 768 px). */
export default function AppShell({ tabs, active, online, simulation, demo, modeControl, banner, badges = {}, children }: Props) {
  return (
    <div className={`shell${simulation ? " is-simulation" : ""}`} data-mode={simulation ? "sim" : "live"}>
      <header className="top-bar">
        <a className="brand" href="#/plan" aria-label="Orbis, go to Plan">
          <LogoMark size={28} />
          <span>Orbis</span>
        </a>
        <div className="top-bar-end">
          {demo && (
            <span className="demo-badge" data-testid="demo-badge">
              Demo
            </span>
          )}
          {modeControl}
        </div>
        <span className="sim-line" aria-hidden="true" />
      </header>

      {banner}

      {!online && (
        <div className="offline-banner" role="status" data-testid="offline-banner">
          <OfflineIcon />
          <span>You are offline. Showing what is saved on this device.</span>
        </div>
      )}

      <main className="content" id="main">
        {children}
      </main>

      <nav className="tab-bar" aria-label="Main">
        {tabs.map((t) => (
          <a
            key={t.id}
            href={hrefFor(t.id)}
            className="tab"
            aria-current={t.id === active ? "page" : undefined}
            data-testid={`tab-${t.id}`}
          >
            <TabIcon tab={t.id} />
            {badges[t.id] && <span className="tab-dot" data-testid={`tab-dot-${t.id}`} aria-hidden="true" />}
            <span className="tab-label">
              {t.label}
              {badges[t.id] && <span className="sr-only"> (new)</span>}
            </span>
          </a>
        ))}
      </nav>
    </div>
  );
}
