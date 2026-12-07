import type { ButtonHTMLAttributes, ReactNode } from "react";
import { useT } from "./Language";

export function Button({
  variant = "primary",
  busy = false,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "quiet"; busy?: boolean }) {
  return (
    // `disabled` after the rest: a caller's disabled={false} never re-enables a busy button
    <button className={`button button-${variant}`} aria-busy={busy || undefined} {...rest} disabled={busy || rest.disabled}>
      {children}
    </button>
  );
}

export function Card({ title, children, actions }: { title?: ReactNode; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="card">
      {title !== undefined && <h2 className="card-title">{title}</h2>}
      {children}
      {actions !== undefined && <div className="card-actions">{actions}</div>}
    </section>
  );
}

export function Notice({ tone = "info", children }: { tone?: "info" | "error" | "ok"; children: ReactNode }) {
  return (
    <div className={`notice notice-${tone}`} role={tone === "error" ? "alert" : "status"}>
      {children}
    </div>
  );
}

export function Loading({ label }: { label?: string }) {
  const t = useT();
  return (
    <p className="loading" role="status">
      {label ?? t("Loading")}…
    </p>
  );
}

/** A table that may scroll sideways on narrow screens: keyboard users can
focus the region to scroll it (WCAG 2.1.1; axe scrollable-region-focusable).
For tables without their own buttons or links. */
export function ScrollRegion({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="table-wrap" tabIndex={0} role="region" aria-label={label}>
      {children}
    </div>
  );
}
