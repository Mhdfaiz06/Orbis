import { Illustration } from "../ui/Brand";

interface Props {
  title: string;
  body?: string;
  action?: { label: string; href: string };
  /** A small illustration above the text (docs/webapp/2_DESIGN.md section 11). */
  art?: "map" | "trip" | "group" | "route";
}

/** A card that says why a screen is empty and what to do next: an illustration, one sentence, one action. */
export default function EmptyState({ title, body, action, art = "map" }: Props) {
  return (
    <section className="card empty-state" data-testid="empty-state">
      <Illustration name={art} width={150} />
      <p className="empty-title">{title}</p>
      {body && <p className="empty-body">{body}</p>}
      {action && (
        <a className="button button-primary" href={action.href}>
          {action.label}
        </a>
      )}
    </section>
  );
}
