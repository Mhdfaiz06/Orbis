// The alert bar (spec 9): up to three alerts at the top of the map ("Heavy rain at Mattupetty Dam · in 12 min"),
// coloured by severity, "+N more"; a tap opens the details with what it affects and honest actions. Information
// only: a change to the plan still needs a proposal (the reroute card) or Replan from here, with consent.
import { useState } from "react";
import type { Alert, AlertAction } from "@shared/types";
import { Sheet } from "../ui/Sheet";
import { Icon } from "../shell/icons";

const ICON: Record<Alert["kind"], string> = { weather: "rain", closure: "closed", traffic: "traffic", crowd: "crowd", hazard: "warn" };
const ACTION_LABEL: Record<AlertAction, string> = {
  continue: "Continue",
  replan: "Replan from here",
  reroute: "Find another route",
  wait: "Wait here",
};

interface Props {
  alerts: Alert[];
  onAction: (alert: Alert, action: AlertAction) => void;
  onDismiss: (id: string) => void;
  /** Lower the bar under the navigation banner. */
  navigating: boolean;
}

const when = (a: Alert) => (a.starts_in_min > 0 ? `in ${a.starts_in_min} min` : "now");

export default function AlertBar({ alerts, onAction, onDismiss, navigating }: Props) {
  const [open, setOpen] = useState<Alert | null>(null);
  const [more, setMore] = useState(false);
  if (!alerts.length) return null;
  const shown = more ? alerts : alerts.slice(0, 3);
  return (
    <>
      <div className={`alert-bar${navigating ? " is-navigating" : ""}`} role="region" aria-label="Alerts" data-testid="alert-bar">
        {shown.map((a) => (
          <button key={a.id} type="button" className={`alert-chip sev-${a.severity}`} onClick={() => setOpen(a)} data-testid="alert" data-affects={a.affects}>
            <Icon name={ICON[a.kind] ?? "warn"} size={18} />
            <span className="alert-text">
              {a.title} · {when(a)}
            </span>
          </button>
        ))}
        {alerts.length > 3 && !more && (
          <button type="button" className="alert-more" onClick={() => setMore(true)} data-testid="alert-more">
            +{alerts.length - 3} more
          </button>
        )}
      </div>
      {open && (
        <Sheet title={open.title} onClose={() => setOpen(null)} testId="alert-sheet">
          <p>{open.detail}</p>
          <p className="small muted">
            {open.affects === "vehicle" ? "Where you are now." : open.affects === "route" ? "On the road ahead." : `At ${open.stop_ids.length === 1 ? "a stop" : `${open.stop_ids.length} stops`} of today's plan.`}
            {open.proposal_id ? " Orbis has a suggested change for it." : " No better plan was found; you choose."}
          </p>
          <div className="row-actions">
            {open.actions.map((x) => (
              <button
                key={x}
                type="button"
                className={`button${x === open.actions[0] ? " button-primary" : ""}`}
                onClick={() => {
                  onAction(open, x);
                  setOpen(null);
                }}
                data-testid={`alert-action-${x}`}
              >
                {ACTION_LABEL[x]}
              </button>
            ))}
            <button
              type="button"
              className="button"
              onClick={() => {
                onDismiss(open.id);
                setOpen(null);
              }}
              data-testid="alert-dismiss"
            >
              Dismiss
            </button>
          </div>
        </Sheet>
      )}
    </>
  );
}
