interface Props {
  title: string;
  body?: string;
  action?: { label: string; href: string };
}

/** A card that says why a screen is empty and what to do next. */
export default function EmptyState({ title, body, action }: Props) {
  return (
    <section className="card empty-state" data-testid="empty-state">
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
