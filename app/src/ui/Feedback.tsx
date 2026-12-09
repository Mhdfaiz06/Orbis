// Small shared pieces: the undo snackbar, a spinner, an error line and the conflict dialog.
import type { Editor } from "@shared/editor/useEditor";
import { Sheet } from "./Sheet";

/** The editor's toast; an edit's toast carries Undo (several seconds, then it goes). */
export function Snackbar({ editor }: { editor: Editor }) {
  const toast = editor.toast;
  if (!toast) return null;
  return (
    <div className={`snackbar ${toast.tone === "error" ? "snackbar-error" : ""}`} role="status" data-testid="snackbar" key={toast.id}>
      <span>{toast.text}</span>
      {toast.undo && (
        <button type="button" className="snackbar-action" onClick={() => void editor.undo()} data-testid="undo">
          Undo
        </button>
      )}
      <button type="button" className="snackbar-close" aria-label="Dismiss" onClick={editor.dismissToast}>
        ×
      </button>
    </div>
  );
}

/** A new build of the app is waiting (service worker update): Reload switches to it. */
export function UpdateBar({ onReload }: { onReload: () => void }) {
  return (
    <div className="snackbar" role="status" data-testid="update-bar">
      <span>A new version of Orbis is ready.</span>
      <button type="button" className="snackbar-action" onClick={onReload}>
        Reload
      </button>
    </div>
  );
}

/** A stale base_version (409): the head must be reloaded before anything else changes, so Reload is the only way on
 * (closing the sheet reloads too). */
export function ConflictDialog({ editor }: { editor: Editor }) {
  if (!editor.conflict) return null;
  const reload = () => void editor.refresh();
  return (
    <Sheet
      title="This trip changed elsewhere"
      onClose={reload}
      testId="conflict-dialog"
      actions={
        <button type="button" className="button button-primary" onClick={reload}>
          Reload
        </button>
      }
    >
      <p className="sheet-text">Someone, or another device, changed this trip. Reload it to see the latest version before you edit again.</p>
    </Sheet>
  );
}

export function Spinner({ label }: { label: string }) {
  return (
    <span className="spinner-wrap" role="status">
      <span className="spinner" aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}

export function ErrorLine({ text, testId }: { text: string | null; testId?: string }) {
  if (!text) return null;
  return (
    <p className="error-line" role="alert" data-testid={testId}>
      {text}
    </p>
  );
}
