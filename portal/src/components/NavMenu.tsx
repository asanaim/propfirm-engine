import { ChevronDown } from "lucide-react";
import { useEffect, useId, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { tk } from "../lib/i18n";
import { Link, usePath } from "../router";
import { useT } from "./Language";

export interface NavLink {
  href: string;
  label: string;
}

export interface NavGroup {
  label: string;
  items: NavLink[];
}

export type NavEntry = NavLink | NavGroup;

export const isGroup = (e: NavEntry): e is NavGroup => "items" in e;

/** Before sign in: the public site's own sections (five, no groups). */
export const PUBLIC_NAV: NavEntry[] = [
  { href: "/shop", label: tk("Challenges") },
  { href: "/#how", label: tk("How it works") },
  { href: "/tools", label: tk("Tools") },
  { href: "/leaderboard", label: tk("Leaderboard") },
  { href: "/#faq", label: tk("FAQ") },
];

/** After sign in: five places, as the back office groups its menu (rule
AC28): what the trader trades, what they are paid and pay, what they read,
and help. Profile and security sit in the account menu. */
export const NAV: NavEntry[] = [
  { href: "/", label: tk("Overview") },
  {
    label: tk("Trading"),
    items: [
      { href: "/accounts", label: tk("Accounts") },
      { href: "/funded", label: tk("Funded") },
      { href: "/shop", label: tk("Challenges") },
      { href: "/offers", label: tk("My offers") },
      { href: "/documents", label: tk("Documents") },
    ],
  },
  {
    label: tk("Payments"),
    items: [
      { href: "/payouts", label: tk("Payouts") },
      { href: "/billing", label: tk("Billing") },
      { href: "/partner", label: tk("Partner area") },
    ],
  },
  {
    label: tk("Insights"),
    items: [
      { href: "/news", label: tk("News") },
      { href: "/analysis", label: tk("Analysis") },
      { href: "/tools", label: tk("Tools") },
      { href: "/leaderboard", label: tk("Leaderboard") },
    ],
  },
  { href: "/support", label: tk("Support") },
];

/** The account menu's places (beside Sign out). */
export const ACCOUNT_NAV: NavLink[] = [
  { href: "/profile", label: tk("Profile") },
  { href: "/security", label: tk("Security") },
];

/** Numbers a menu item (--i) for the staggered entrance, as the back
office numbers its menu: each item starts a little after the one before. */
export function stagger(i: number): CSSProperties {
  return { "--i": i } as CSSProperties;
}

/** Whether `path` is this link's page (an account's pages count as Accounts). */
export function isCurrent(href: string, path: string): boolean {
  if (href === "/") return path === "/";
  return path === href || path.startsWith(`${href}/`);
}

/** A button that opens a short list below it (the disclosure pattern):
closed by Escape, by a click elsewhere and by moving to another page. */
export function Dropdown({ label, current, children, className, ariaLabel, onOpen }: { label: ReactNode; current: boolean; children: ReactNode; className?: string; ariaLabel?: string; onOpen?: () => void }) {
  const [open, setOpen] = useState(false);
  const path = usePath();
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const [shownFor, setShownFor] = useState(path);
  if (shownFor !== path) {
    setShownFor(path); // moved to another page: close
    setOpen(false);
  }
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (box.current !== null && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        button.current?.focus();
      }
    };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", key);
    };
  }, [open]);
  return (
    <div className={`dropdown${className === undefined ? "" : ` ${className}`}`} ref={box}>
      <button
        ref={button}
        type="button"
        className="dropdown-button"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        aria-label={ariaLabel}
        data-current={current ? "true" : undefined}
        onClick={() => {
          if (!open) onOpen?.();
          setOpen(!open);
        }}
      >
        {label}
        <ChevronDown aria-hidden="true" />
      </button>
      {/* rendered only while open: a closed list is not in the page at all,
          so no style can show it (a display rule once overrode `hidden`) */}
      {open ? (
        <ul id={id} className="dropdown-list">
          {children}
        </ul>
      ) : null}
    </div>
  );
}

/** The main menu: links, and groups that open a short list. */
export function MainNav({ entries }: { entries: NavEntry[] }) {
  const t = useT();
  const path = usePath();
  return (
    <nav aria-label={t("Main")}>
      <ul>
        {entries.map((entry, n) =>
          isGroup(entry) ? (
            <li key={entry.label} style={stagger(n)}>
              <Dropdown label={t(entry.label)} current={entry.items.some((i) => isCurrent(i.href, path))}>
                {entry.items.map((item, i) => (
                  <li key={item.href} style={stagger(i)}>
                    <Link href={item.href} aria-current={isCurrent(item.href, path) ? "page" : undefined}>
                      {t(item.label)}
                    </Link>
                  </li>
                ))}
              </Dropdown>
            </li>
          ) : (
            <li key={entry.href} style={stagger(n)}>
              {entry.href.startsWith("/#") ? (
                <a href={entry.href}>{t(entry.label)}</a>
              ) : (
                <Link href={entry.href} aria-current={isCurrent(entry.href, path) ? "page" : undefined}>
                  {t(entry.label)}
                </Link>
              )}
            </li>
          ),
        )}
      </ul>
    </nav>
  );
}

/** The signed in menu without the partner area while the partner program is
not open to the trader (off by default; D-15.82). */
export function navFor(partner: boolean): NavEntry[] {
  if (partner) return NAV;
  return NAV.map((e) => (isGroup(e) ? { ...e, items: e.items.filter((i) => i.href !== "/partner") } : e));
}
