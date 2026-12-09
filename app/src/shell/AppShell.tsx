import type { ReactNode } from "react";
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
  children: ReactNode;
}

/** Top bar, banners, content, and the tab bar (bottom on phones, a left rail from 768 px). */
export default function AppShell({ tabs, active, online, simulation, demo, modeControl, banner, children }: Props) {
  return (
    <div className={`shell${simulation ? " is-simulation" : ""}`} data-mode={simulation ? "sim" : "live"}>
      <header className="top-bar">
        <span className="brand">Orbis</span>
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
            <span className="tab-label">{t.label}</span>
          </a>
        ))}
      </nav>
    </div>
  );
}
