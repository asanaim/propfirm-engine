import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useAuth } from "../auth/AuthProvider";
import { ApiError, createApi, type Api } from "./client";
import type { Me } from "./types";
import { tk } from "../lib/i18n";

const ApiContext = createContext<Api | null>(null);

export function ApiProvider({ base, children, fetcher }: { base: string; children: ReactNode; fetcher?: typeof fetch }) {
  const { accessToken } = useAuth();
  const api = useMemo(() => createApi(base, accessToken, fetcher), [base, accessToken, fetcher]);
  return <ApiContext.Provider value={api}>{children}</ApiContext.Provider>;
}

export function useApi(): Api {
  const api = useContext(ApiContext);
  if (api === null) throw new Error("useApi outside ApiProvider");
  return api;
}

export type MeState =
  | { status: "loading" }
  | { status: "anonymous" }
  | { status: "unregistered" }
  | { status: "ready"; me: Me }
  | { status: "error"; error: string };

/** What a failed GET /me says to the trader, as a text to show through
`t()`. A staff login is refused here (staff do not trade; D-14.19): it is
told where to go. Any other failure gets one translated sentence, never the
raw error text (audit L31). */
export function meError(error: unknown): string {
  if (error instanceof ApiError && error.status === 403 && (error.code === "staff_trading_banned" || error.code === "wrong_app")) {
    return tk("This is a staff login. Staff do not hold accounts here: sign out and use the Office.");
  }
  if (error instanceof ApiError && error.status === 403 && error.code === "sign_in_method_off") {
    // rule AC26 (D-15.44): the admins switched this way of signing in off
    return tk("This way of signing in is switched off. Sign out and sign in another way.");
  }
  return tk("Your account could not be loaded. Try again in a moment.");
}

/** The signed-in customer: GET /me (404: not registered yet). */
export function useMe(): MeState & { reload: () => void } {
  const api = useApi();
  const auth = useAuth();
  const [round, setRound] = useState(0);
  const [fetched, setFetched] = useState<{ round: number; state: MeState } | null>(null);
  const signedIn = auth.status === "signed_in";
  useEffect(() => {
    if (!signedIn) return;
    let alive = true;
    api.get<Me>("/me").then(
      (me) => {
        if (alive) setFetched({ round, state: { status: "ready", me } });
      },
      (error: unknown) => {
        if (!alive) return;
        const state: MeState =
          error instanceof ApiError && error.status === 404
            ? { status: "unregistered" }
            : { status: "error", error: meError(error) };
        setFetched({ round, state });
      },
    );
    return () => {
      alive = false;
    };
  }, [api, signedIn, round]);
  const reload = useCallback(() => {
    setRound((r) => r + 1);
  }, []);
  let state: MeState;
  if (auth.status === "loading") state = { status: "loading" };
  else if (!signedIn) state = { status: "anonymous" };
  else if (fetched === null) state = { status: "loading" };
  else state = fetched.state; // a reload keeps showing the last answer until the next
  return { ...state, reload };
}
