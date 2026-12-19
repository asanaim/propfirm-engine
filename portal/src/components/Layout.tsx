import { LogIn, LogOut, Menu, Moon, PanelLeft, PanelTop, Sun, UserPlus, UserRound, X } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { useAuth } from "../auth/AuthProvider";
import { PolicyGate, PolicyLinks } from "../pages/PolicyPages";
import { Link, usePath } from "../router";
import { NewsletterForm } from "./Newsletter";
import { PushInvite } from "./PushInvite";
import { TrackingConsent } from "./TrackingConsent";
import { useBrand } from "./Brand";
import { LanguagePicker, useT } from "./Language";
import { ACCOUNT_NAV, Dropdown, isCurrent, MainNav, navFor, PUBLIC_NAV, stagger } from "./NavMenu";
import { useApi } from "../api/ApiProvider";
import { browserPush, stopPushHere } from "../lib/push";
import { AccountSwitcher, NoticeBell } from "./HeaderTools";
import { SideMenu, useMenuPlace } from "./SideMenu";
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

/** Whether the partner program is open to the signed in trader (D-15.82);
false until known, and when it cannot be read. */
function usePartnerOpen(signedIn: boolean): boolean {
  const api = useApi();
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!signedIn) return;
    let on = true;
    api.get<{ on: boolean }>("/me/referrals/open").then(
      (got) => {
        if (on) setOpen(got.on);
      },
      () => undefined,
    );
    return () => {
      on = false;
    };
  }, [api, signedIn]);
  return signedIn && open;
}

export function Layout({ children }: { children: ReactNode }) {
  const auth = useAuth();
  const api = useApi();
  const partner = usePartnerOpen(auth.status === "signed_in");
  const path = usePath();
  const [theme, toggle] = useTheme();
  const site = useSiteStatus();
  const brand = useBrand();
  const t = useT();
  // on a phone the menu is a drawer behind a button (D-15.89), closed on
  // moving to another page
  const [menuOpen, setMenuOpen] = useState(false);
  const [place, choosePlace] = useMenuPlace();
  const entries = auth.status === "signed_in" ? navFor(partner) : PUBLIC_NAV;
  const left = auth.status === "signed_in" && place === "left"; // D-15.90
  const [menuPath, setMenuPath] = useState(path);
  if (menuPath !== path) {
    setMenuPath(path);
    setMenuOpen(false);
  }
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
        <button
          type="button"
          className="icon-button menu-toggle"
          aria-expanded={menuOpen}
          aria-controls="main-menu"
          onClick={() => {
            setMenuOpen(!menuOpen);
          }}
        >
          {menuOpen ? <X aria-hidden="true" /> : <Menu aria-hidden="true" />}
          <span className="visually-hidden">{t("Menu")}</span>
        </button>
        <div id="main-menu" className={`main-menu${menuOpen ? " open" : ""}${left ? " beside" : ""}`}>
          <MainNav entries={entries} />
        </div>
        <div className="topbar-actions">
          {auth.status === "signed_in" ? (
            <>
              <AccountSwitcher />
              <NoticeBell />
            </>
          ) : null}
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
            <Dropdown className="account-menu" label={<><UserRound aria-hidden="true" /> <span className="account-word">{t("Account")}</span></>} current={ACCOUNT_NAV.some((i) => isCurrent(i.href, path))}>
              {ACCOUNT_NAV.map((item, i) => (
                <li key={item.href} style={stagger(i)}>
                  <Link href={item.href} aria-current={isCurrent(item.href, path) ? "page" : undefined}>
                    {t(item.label)}
                  </Link>
                </li>
              ))}
              <li style={stagger(ACCOUNT_NAV.length)}>
                <button
                  type="button"
                  onClick={() => {
                    choosePlace(left ? "top" : "left");
                  }}
                >
                  {left ? <PanelTop aria-hidden="true" /> : <PanelLeft aria-hidden="true" />} {left ? t("Menu on top") : t("Menu on the left")}
                </button>
              </li>
              <li style={stagger(ACCOUNT_NAV.length + 1)}>
                <button type="button" onClick={() => void stopPushHere(browserPush, (endpoint) => api.post("/me/push/off", { endpoint })).then(() => auth.signOut())}>
                  <LogOut aria-hidden="true" /> {t("Sign out")}
                </button>
              </li>
            </Dropdown>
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
      <PushInvite />
      <div className={left ? "shell with-side" : "shell"}>
        {left ? <SideMenu entries={entries} /> : null}
        <main id="main" tabIndex={-1}>
          <PolicyGate />
          {children}
        </main>
      </div>
      <footer className="footer">
        <p>{t("Trading on this platform is simulated. Nothing here is investment advice.")}</p>
        <FooterContact contact={site.contact} />
        <NewsletterForm />
        <p>
          <Link href="/about">{t("About us")}</Link>
          <Link href="/how-payouts-work">{t("How payouts work")}</Link>
          <Link href="/proof">{t("Proof")}</Link>
          <PolicyLinks />
          <Link href="/notices">{t("Open-source notices")}</Link>
          <TrackingConsent />
        </p>
      </footer>
    </>
  );
}
