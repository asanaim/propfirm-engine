import { InMemoryWebStorage, UserManager, WebStorageStateStore, type User } from "oidc-client-ts";
import type { AuthProvider } from "react-admin";
import { ApiError, StepUpRequired, type Api } from "./api";
import { browserPush, stopPushHere } from "./push";

/** Staff sign in through Keycloak's `backoffice` client: Authorization Code
with PKCE, tokens in memory only, and always with a second factor (the API
refuses a staff login without one). */
export function createManager(authority: string, clientId: string, origin: string): UserManager {
  return new UserManager({
    authority,
    client_id: clientId,
    redirect_uri: `${origin}/callback`,
    silent_redirect_uri: `${origin}/silent`,
    post_logout_redirect_uri: `${origin}/`,
    response_type: "code",
    scope: "openid",
    userStore: new WebStorageStateStore({ store: new InMemoryWebStorage() }),
    // a sign-in may take as long as Keycloak's own login timeout (30
    // minutes: a first authenticator set-up); the default is 15
    staleStateAgeInSeconds: CALLBACK_MAX_AGE_S,
    automaticSilentRenew: true,
  });
}

export interface Me {
  access: {
    sid: string | null;
    tier: string | null;
    title: string | null;
    permissions: string[];
    sections: Record<string, string>;
  };
  member: { name: string; email: string | null } | null;
}

let current: User | null = null;

/** Why the last sign-in was refused here (D-14.19), shown on the sign-in
page; cleared by the next sign-in. */
let refused: "not_staff" | "wrong_app" | null = null;

export function refusedSignIn(): "not_staff" | "wrong_app" | null {
  return refused;
}

/** Why the last sign-in did not open the Office, in words, when it was
not a trader's login: shown on the sign-in page, never a silent return.
Kept in the tab's session storage too: signing out through Keycloak
reloads the page, which would lose it (D-15.30). */
let problem: string | null = null;
const PROBLEM_KEY = "pipridge.office.signInProblem";

function setProblem(text: string | null): void {
  problem = text;
  try {
    if (text === null) sessionStorage.removeItem(PROBLEM_KEY);
    else sessionStorage.setItem(PROBLEM_KEY, text);
  } catch {
    // storage unavailable: the reason stays for this page only
  }
}

export function signInProblem(): string | null {
  if (problem !== null) return problem;
  try {
    return sessionStorage.getItem(PROBLEM_KEY);
  } catch {
    return null;
  }
}

/** How old a sign-in may be when it comes back (Keycloak's login timeout). */
export const CALLBACK_MAX_AGE_S = 30 * 60;

/** The words for a sign-in whose answer could not be redeemed at /callback. */
export function callbackProblemText(error: unknown): string {
  const message = error instanceof Error ? error.message : "unknown error";
  if (/no matching state/i.test(message)) {
    return "That sign-in could not be finished here: its page was reloaded or opened again from the history, it was started in another browser, or it took longer than 30 minutes. Sign in again.";
  }
  return `The sign-in could not be finished (${message}). Sign in again.`;
}

/** Remember why the callback failed, to show on the sign-in page. */
export function noteCallbackProblem(error: unknown): void {
  setProblem(callbackProblemText(error));
}

/** The words for a sign-in the API did not accept. */
export function problemText(error: unknown): string {
  if (error instanceof StepUpRequired || (error instanceof ApiError && error.code === "mfa_required")) {
    return "This sign-in had no second factor (a first sign-in that only set up the authenticator app has none). Sign in again and enter the code from your authenticator app.";
  }
  if (error instanceof ApiError && error.status === 401) {
    return `The API did not accept this sign-in (${error.message}). Sign in again; if this repeats, the API's identity settings (OIDC_ISSUER, OIDC_JWKS_URL) do not match the sign-in server.`;
  }
  if (error instanceof ApiError && (error.status >= 500 || error.code === "unreachable" || error.code === "bad_answer")) {
    return `The Office could not reach the API: ${error.message}. Check that the api service is running, then sign in again.`;
  }
  if (error instanceof TypeError) return "The Office could not reach the API (network error). Check that the api service is running, then sign in again.";
  return `The sign-in did not complete: ${error instanceof Error ? error.message : "unknown error"}.`;
}

/** The Keycloak session this tab signed in to with its own password and
second factor (prompt=login): its `sid` and `auth_time`, kept in the tab's
session storage (D-15.135). A silent sign-in (prompt=none) is answered by
any live session of the realm, such as one a closed Office tab or the
trader portal left open, so its result is kept only when it is that same
session. A new tab has no record and always asks for the password. */
const SIGN_IN_KEY = "pipridge.office.signIn";

function sessionOf(user: User | null): string | null {
  const sid = user?.profile.sid;
  const at = user?.profile.auth_time;
  if (typeof sid !== "string" || sid === "" || typeof at !== "number") return null;
  return `${sid}:${at}`;
}

/** Record the session of a sign-in made here with prompt=login. */
export function noteSignIn(user: User): void {
  try {
    const session = sessionOf(user);
    if (session === null) sessionStorage.removeItem(SIGN_IN_KEY);
    else sessionStorage.setItem(SIGN_IN_KEY, session);
  } catch {
    // storage unavailable: no silent sign-in is accepted in this tab
  }
}

function forgetSignIn(): void {
  try {
    sessionStorage.removeItem(SIGN_IN_KEY);
  } catch {
    // nothing kept
  }
}

/** Whether a user the manager holds or a silent sign-in returned belongs to
this tab's own sign-in. */
export function ownSignIn(user: User | null): boolean {
  const session = sessionOf(user);
  if (session === null) return false;
  try {
    return sessionStorage.getItem(SIGN_IN_KEY) === session;
  } catch {
    return false;
  }
}

/** The access token, renewed silently when it has expired; a user of
another session than this tab's own sign-in is dropped (D-15.135). */
export function tokenSource(manager: UserManager): () => Promise<string | null> {
  return async () => {
    if (current === null || current.expired === true || !ownSignIn(current)) {
      current = await manager.getUser();
      if (current === null || current.expired === true || !ownSignIn(current)) {
        try {
          current = await manager.signinSilent();
        } catch {
          current = null;
        }
        if (current !== null && !ownSignIn(current)) {
          current = null;
          await manager.removeUser();
        }
      }
    }
    return current?.access_token ?? null;
  };
}

/** Sign in again now (max_age=0): for approvals the API wants a fresh
second factor (step-up). */
export function stepUp(manager: UserManager): Promise<void> {
  return manager.signinRedirect({ max_age: 0, state: { returnTo: window.location.hash } });
}

/** How long one answer of /staff/me serves the identity and permission
checks (react-admin asks for both on many screens; the API builds the whole
staff page each time). The My work screen still asks for its own. */
export const ME_TTL_MS = 30_000;

/** One shared, short-lived /staff/me for the auth checks: concurrent asks
share one request, and a failed one is not kept. */
export function sharedMe(api: Api, now: () => number = Date.now): { get: () => Promise<Me>; drop: () => void } {
  let kept: { at: number; me: Promise<Me> } | null = null;
  return {
    get() {
      if (kept !== null && now() - kept.at < ME_TTL_MS) return kept.me;
      const me = api.get<Me>("/staff/me");
      const entry = { at: now(), me };
      kept = entry;
      me.catch(() => {
        if (kept === entry) kept = null;
      });
      return me;
    },
    drop() {
      kept = null;
    },
  };
}

export function authProvider(manager: UserManager, api: Api): AuthProvider {
  const staffMe = sharedMe(api);
  return {
    async login() {
      const back = window.location.hash === "#/login" ? "" : window.location.hash;
      refused = null;
      setProblem(null);
      // D-14.19: always ask for the password and second factor here; a
      // Keycloak session opened in the trader portal is never reused
      await manager.signinRedirect({ prompt: "login", state: { returnTo: back } });
    },
    async logout() {
      const user = await manager.getUser();
      // L20: this browser stops showing staff notifications once signed out
      if (user !== null) await stopPushHere(browserPush, (endpoint) => api.post("/staff/push/off", { endpoint }));
      current = null;
      staffMe.drop();
      forgetSignIn();
      await manager.removeUser();
      // end the Keycloak session too, or the next sign-in skips the second factor
      if (user?.id_token !== undefined) await manager.signoutRedirect({ id_token_hint: user.id_token });
    },
    async checkAuth() {
      if ((await tokenSource(manager)()) === null) throw new Error("not signed in");
      try {
        await staffMe.get();
      } catch (error) {
        if (error instanceof ApiError && error.status === 403 && (error.code === "not_staff" || error.code === "wrong_app")) {
          // D-14.19: a trader's login never stays in the Office
          refused = error.code;
          current = null;
          staffMe.drop();
          await manager.removeUser();
          throw new Error("not a staff login", { cause: error });
        }
        if (error instanceof ApiError && error.status === 403) return; // screening: its own screen
        // anything else would leave a blank Office or a silent return to the
        // sign-in page: sign out here and say why on the sign-in page
        setProblem(problemText(error));
        current = null;
        staffMe.drop();
        await manager.removeUser();
        throw new Error("sign-in not accepted", { cause: error });
      }
    },
    checkError(error: unknown) {
      if (error instanceof StepUpRequired) return Promise.resolve(); // shown with its own button
      if (error instanceof ApiError && error.status === 401) {
        setProblem(problemText(error));
        return Promise.reject(new Error("signed out"));
      }
      return Promise.resolve();
    },
    async getIdentity() {
      if ((await tokenSource(manager)()) === null) return { id: "anonymous" };
      const me = await staffMe.get();
      const name = me.member?.name ?? current?.profile.email ?? "staff";
      return { id: me.access.sid ?? current?.profile.sub ?? "me", fullName: `${name} (${me.access.title ?? "-"})` };
    },
    async getPermissions() {
      if ((await tokenSource(manager)()) === null) return [];
      const me = await staffMe.get();
      return me.access.permissions;
    },
  };
}

/** After Keycloak's redirect: redeem the code, go back where we were. */
export async function completeSignIn(manager: UserManager): Promise<void> {
  const user = await manager.signinRedirectCallback();
  noteSignIn(user);
  current = user;
  const state = user.state as { returnTo?: unknown } | undefined;
  const back = typeof state?.returnTo === "string" ? state.returnTo : "";
  window.history.replaceState(null, "", `/${back}`);
}
