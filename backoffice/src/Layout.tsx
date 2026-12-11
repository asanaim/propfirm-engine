import { Box, useTheme } from "@mui/material";
import { type ReactNode, Suspense, useEffect, useState } from "react";
import { AppBar, Layout as RaLayout, TitlePortal } from "react-admin";
import { useLocation } from "react-router-dom";
import { CommandSearch } from "./CommandSearch";
import { preloadScreens } from "./lazyPage";
import { Menu } from "./Menu";
import { NotificationBell } from "./NotificationBell";
import { OfficePushInvite } from "./OfficePush";
import { StaffUserMenu } from "./StaffUserMenu";
import { StepUpPrompt } from "./StepUpPrompt";

/** The top bar: the pipridge logo (the reverse logo: the bar is ink in both
themes), "Office", the page's title, the Ctrl+K search (AC06), then
the notifications bell beside the account button. */
export function BrandBar() {
  return (
    <AppBar color="inherit" className="brand-bar" userMenu={<StaffUserMenu />}>
      <Box component="a" href="#/" aria-label="pipridge Office home" sx={{ display: "flex", alignItems: "center", gap: 1.25, mr: 2.5 }}>
        <img src="/brand/logo-on-dark.svg" alt="" width={124} height={30} style={{ display: "block", height: 30, width: "auto" }} />
        <Box component="span" className="brand-bar-label">
          Office
        </Box>
      </Box>
      <TitlePortal variant="h6" className="brand-bar-title" />
      <CommandSearch />
      <NotificationBell />
    </AppBar>
  );
}

/** Mirrors the MUI theme's mode on <html data-theme>, so CSS and the
terrain pick the colours of the theme in use. */
export function useThemeMark(): void {
  const mode = useTheme().palette.mode;
  useEffect(() => {
    document.documentElement.dataset.theme = mode;
  }, [mode]);
}

/** Shown only when a screen takes longer than a moment to arrive, so a
fast change never flashes it; it keeps the page's height. */
export function PageWait() {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setShown(true);
    }, 250);
    return () => {
      window.clearTimeout(timer);
    };
  }, []);
  return (
    <p className="page-loading" aria-busy="true" style={{ visibility: shown ? "visible" : "hidden" }}>
      Loading…
    </p>
  );
}

export function Layout({ children }: { children: ReactNode }) {
  useThemeMark();
  const { pathname } = useLocation();
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);
  useEffect(() => preloadScreens(), []);
  return (
    <RaLayout menu={Menu} appBar={BrandBar}>
      <OfficePushInvite />
      {/* keyed by the page, so each new page fades in (still for reduced motion) */}
      <div key={pathname} className="page-fade">
        <Suspense fallback={<PageWait />}>{children}</Suspense>
      </div>
      <StepUpPrompt />
    </RaLayout>
  );
}
