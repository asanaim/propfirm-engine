import "@fontsource-variable/inter";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { ApiProvider } from "./api/ApiProvider";
import { BrandProvider } from "./components/Brand";
import { LanguageProvider } from "./components/Language";
import { AuthProvider } from "./auth/AuthProvider";
import { createManager } from "./auth/session";
import { config } from "./config";
import "./styles/portal.css";
import { startTracking } from "./lib/tracking";

// the web server writes each page's own title (review D10); in development
// there is none, so the app's name
if (document.title === "") document.title = "pipridge";

const manager = createManager(config.authority, config.clientId, window.location.origin);

if (window.location.pathname === "/silent") {
  // the hidden frame of a silent sign-in: hand the answer to the portal, no UI
  void manager.signinSilentCallback();
} else {
  // a referral link (D-14.15) and where the visit came from (D-15.52), kept
  // only once the visitor may be tracked (D-15.58); this site and its sign-in
  // server are not referrers
  startTracking(
    window.location.search,
    document.referrer,
    [window.location.hostname, new URL(config.authority, window.location.href).hostname],
    Date.now(),
  );
  const root = document.getElementById("root");
  if (root === null) throw new Error("no #root");
  createRoot(root).render(
    <StrictMode>
      <AuthProvider manager={manager}>
        <ApiProvider base={config.apiBase}>
          <BrandProvider>
            <LanguageProvider>
              <App />
            </LanguageProvider>
          </BrandProvider>
        </ApiProvider>
      </AuthProvider>
    </StrictMode>,
  );
}
