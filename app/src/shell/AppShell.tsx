import type { ReactNode } from "react";
import { OfflineIcon, TabIcon } from "./icons";
import { hrefFor, type TabDef, type TabId } from "./routes";

interface Props {
  tabs: TabDef[];
  active: TabId;
  modeLabel: string | null;
  online: boolean;
  children: ReactNode;
}

/** Top bar, offline banner, content, and the tab bar (bottom on phones, a left rail from 768 px). */
export default function AppShell({ tabs, active, modeLabel, online, children }: Props) {
  return (
    <div className="shell">
      <header className="top-bar">
        <span className="brand">Orbis</span>
        {modeLabel && (
          <span className="mode-chip" data-testid="mode-chip">
            {modeLabel}
          </span>
        )}
      </header>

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
