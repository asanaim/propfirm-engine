import { LogIn, LogOut, Moon, Sun, UserPlus } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { useAuth } from "../auth/AuthProvider";
import { PolicyGate, PolicyLinks } from "../pages/PolicyPages";
import { Link, usePath } from "../router";
import { NewsletterForm } from "./Newsletter";
import { useBrand } from "./Brand";
import { LanguagePicker, useT } from "./Language";
import { tk } from "../lib/i18n";
import { FooterContact, MaintenanceBanner, TradingNoticeBanner, useSiteStatus } from "./SiteStatus";

type Theme = "light" | "dark";
const THEME_KEY = "portal-theme";

function storedTheme(): Theme | null {
  try {
    const value = window.localStorage.getItem(THEME_KEY);
    return value === "light" || value === "dark" ? value : null;
  } catch {
    return null; // storage blocked: follow the system
  }
}

function useTheme(): [Theme, () => void] {
  const system: Theme = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  const [theme, setTheme] = useState<Theme>(storedTheme() ?? system);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  const toggle = () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    try {
      window.localStorage.setItem(THEME_KEY, next);
    } catch {
      // not remembered; the choice still applies now
    }
  };
  return [theme, toggle];
}

/** Before sign in: the public site's own sections, as FTMO and FundedNext
show (the trader dashboard's pages appear only after sign in). */
const PUBLIC_NAV = [
  { href: "/shop", label: tk("Challenges") },
  { href: "/#how", label: tk("How it works") },
  { href: "/tools", label: tk("Tools") },
  { href: "/leaderboard", label: tk("Leaderboard") },
  { href: "/#faq", label: tk("FAQ") },
];

const NAV = [
  { href: "/", label: tk("Overview") },
  { href: "/accounts", label: tk("Accounts") },
  { href: "/shop", label: tk("Challenges") },
  { href: "/funded", label: tk("Funded") },
  { href: "/payouts", label: tk("Payouts") },
  { href: "/certificates", label: tk("Certificates") },
  { href: "/leaderboard", label: tk("Leaderboard") },
  { href: "/news", label: tk("News") },
  { href: "/analysis", label: tk("Analysis") },
  { href: "/tools", label: tk("Tools") },
  { href: "/billing", label: tk("Billing") },
  { href: "/support", label: tk("Support") },
  { href: "/profile", label: tk("Profile") },
];

export function Layout({ children }: { children: ReactNode }) {
  const auth = useAuth();
  const path = usePath();
  const [theme, toggle] = useTheme();
  const site = useSiteStatus();
  const brand = useBrand();
  const t = useT();
  return (
    <>
      <a className="skip" href="#main">
        {t("Skip to content")}
      </a>
      <header className="topbar">
        <Link className="brand" href="/" aria-label={t("{brand} home", { brand: brand.name })}>
          <img className="logo-on-light" src={brand.logo} alt="" width="108" height="26" />
          <img className="logo-on-dark" src={brand.logo_on_dark} alt="" width="108" height="26" />
        </Link>
        <nav aria-label={t("Main")}>
          <ul>
            {auth.status === "signed_in"
              ? NAV.map((item) => (
                  <li key={item.href}>
                    <Link href={item.href} aria-current={path === item.href ? "page" : undefined}>
                      {t(item.label)}
                    </Link>
                  </li>
                ))
              : PUBLIC_NAV.map((item) =>
                  item.href.startsWith("/#") ? (
                    <li key={item.href}>
                      <a href={item.href}>{t(item.label)}</a>
                    </li>
                  ) : (
                    <li key={item.href}>
                      <Link href={item.href} aria-current={path === item.href ? "page" : undefined}>
                        {t(item.label)}
                      </Link>
                    </li>
                  ),
                )}
          </ul>
        </nav>
        <div className="topbar-actions">
          <LanguagePicker />
          <button
            type="button"
            className="icon-button"
            onClick={toggle}
            aria-label={theme === "dark" ? t("Use light theme") : t("Use dark theme")}
          >
            {theme === "dark" ? <Sun aria-hidden="true" /> : <Moon aria-hidden="true" />}
          </button>
          {auth.status === "signed_in" ? (
            <button type="button" className="button button-quiet" onClick={() => void auth.signOut()}>
              <LogOut aria-hidden="true" /> {t("Sign out")}
            </button>
          ) : (
            <>
              <button type="button" className="button button-quiet" onClick={() => void auth.signIn()}>
                <LogIn aria-hidden="true" /> {t("Sign in")}
              </button>
              {site.status.registering ? (
                <button type="button" className="button button-primary button-small" onClick={() => void auth.signUp("/")}>
                  <UserPlus aria-hidden="true" /> {t("Get started")}
                </button>
              ) : null}
            </>
          )}
        </div>
      </header>
      <MaintenanceBanner status={site.status} />
      <TradingNoticeBanner status={site.status} />
      <main id="main" tabIndex={-1}>
        <PolicyGate />
        {children}
      </main>
      <footer className="footer">
        <p>{t("Trading on this platform is simulated. Nothing here is investment advice.")}</p>
        <FooterContact contact={site.contact} />
        <NewsletterForm />
        <p>
          <PolicyLinks />
          <Link href="/notices">{t("Open-source notices")}</Link>
        </p>
      </footer>
    </>
  );
}
