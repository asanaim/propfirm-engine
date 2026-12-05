import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createApi } from "./api";
import { App } from "./App";
import { completeSignIn, createManager, noteCallbackProblem, tokenSource } from "./auth";
import { config } from "./config";
import "@fontsource-variable/inter";
import "./backoffice.css";

const manager = createManager(config.authority, config.clientId, window.location.origin);

function start(): void {
  const root = document.getElementById("root");
  if (root === null) throw new Error("no #root");
  const api = createApi(config.apiBase, tokenSource(manager));
  createRoot(root).render(
    <StrictMode>
      <App api={api} manager={manager} />
    </StrictMode>,
  );
}

if (window.location.pathname === "/silent") {
  void manager.signinSilentCallback(); // the hidden frame of a silent renewal
} else if (window.location.pathname === "/callback") {
  completeSignIn(manager).then(start, (e: unknown) => {
    // the sign-in server's answer could not be redeemed (a reloaded or
    // reused callback, a sign-in too old): the sign-in page says why and
    // offers a fresh one, never a dead page
    noteCallbackProblem(e);
    window.history.replaceState(null, "", "/");
    start();
  });
} else {
  start();
}
