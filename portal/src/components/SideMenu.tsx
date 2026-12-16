import {
  BadgeDollarSign,
  BarChart3,
  Calculator,
  ChevronsLeft,
  ChevronsRight,
  FileText,
  Gift,
  Handshake,
  LayoutDashboard,
  LifeBuoy,
  type LucideIcon,
  Newspaper,
  Receipt,
  ShoppingBag,
  Trophy,
  Wallet,
  Award,
} from "lucide-react";
import { useState } from "react";
import { Link, usePath } from "../router";
import { useT } from "./Language";
import { isCurrent, isGroup, type NavEntry, stagger } from "./NavMenu";

/** Where the signed in menu sits (D-15.90): in the top bar (the default,
D-15.25) or down the left side, a choice each viewer makes. */
export type MenuPlace = "top" | "left";

const PLACE_KEY = "pipridge.menu.place";
const FOLD_KEY = "pipridge.menu.folded";

function stored(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function store(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // not remembered; the choice still applies now
  }
}

/** The viewer's menu place, remembered in this browser. */
export function useMenuPlace(): [MenuPlace, (next: MenuPlace) => void] {
  const [place, setPlace] = useState<MenuPlace>(stored(PLACE_KEY) === "left" ? "left" : "top");
  const choose = (next: MenuPlace) => {
    setPlace(next);
    store(PLACE_KEY, next);
  };
  return [place, choose];
}

/** An icon per place, for the folded menu. */
export const ICONS: Record<string, LucideIcon> = {
  "/": LayoutDashboard,
  "/accounts": Wallet,
  "/funded": Award,
  "/shop": ShoppingBag,
  "/offers": Gift,
  "/documents": FileText,
  "/payouts": BadgeDollarSign,
  "/billing": Receipt,
  "/partner": Handshake,
  "/news": Newspaper,
  "/analysis": BarChart3,
  "/tools": Calculator,
  "/leaderboard": Trophy,
  "/support": LifeBuoy,
};

/** The menu down the left side (build plan section 9, part C; D-15.90):
every place under its group's heading, open at once; folds to icons, the
fold remembered in this browser. */
export function SideMenu({ entries }: { entries: NavEntry[] }) {
  const t = useT();
  const path = usePath();
  const [folded, setFolded] = useState(stored(FOLD_KEY) === "1");
  const fold = () => {
    setFolded(!folded);
    store(FOLD_KEY, folded ? "0" : "1");
  };
  let n = 0; // each row's place, so the menu rises in row by row
  const item = (href: string, label: string) => {
    const Icon = ICONS[href] ?? LayoutDashboard;
    return (
      <li key={href} style={stagger(n++)}>
        <Link href={href} aria-current={isCurrent(href, path) ? "page" : undefined} title={folded ? t(label) : undefined}>
          <Icon aria-hidden="true" />
          <span className="side-label">{t(label)}</span>
        </Link>
      </li>
    );
  };
  return (
    <aside className={folded ? "side-menu folded" : "side-menu"}>
      <nav aria-label={t("Main")}>
        {entries.map((e) =>
          isGroup(e) ? (
            <section key={e.label} aria-label={t(e.label)}>
              <h2 className="side-group" style={stagger(n++)}>
                {t(e.label)}
              </h2>
              <ul>{e.items.map((i) => item(i.href, i.label))}</ul>
            </section>
          ) : (
            <ul key={e.href}>{item(e.href, e.label)}</ul>
          ),
        )}
      </nav>
      <button type="button" className="side-fold" aria-pressed={folded} onClick={fold}>
        {folded ? <ChevronsRight aria-hidden="true" /> : <ChevronsLeft aria-hidden="true" />}
        <span className="side-label">{folded ? t("Show names") : t("Fold to icons")}</span>
      </button>
    </aside>
  );
}
