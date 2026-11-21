import type { ReactNode } from "react";

/**
 * Opens every inner page: a short mono label, the title on the left edge and its
 * one-line description on the right, the same arrangement as the home page bands.
 */
export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow: string;
  title: string;
  description: string;
  actions?: ReactNode;
}) {
  // A label that only repeats the title adds nothing.
  const showEyebrow = eyebrow.trim().toLowerCase() !== title.trim().toLowerCase();
  return (
    <header className="page-header">
      <div className="page-header-main">
        {showEyebrow ? <p className="eyebrow">{eyebrow}</p> : null}
        <h1>{title}</h1>
      </div>
      <div className="page-header-side">
        <p className="subtitle">{description}</p>
        {actions}
      </div>
    </header>
  );
}
