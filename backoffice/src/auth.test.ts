import type { User, UserManager } from "oidc-client-ts";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, createApi, StepUpRequired, type Api } from "./api";
import { authProvider, CALLBACK_MAX_AGE_S, callbackProblemText, createManager, noteCallbackProblem, noteSignIn, ownSignIn, problemText, refusedSignIn, signInProblem, tokenSource } from "./auth";

/** A user of Keycloak session `sid`, signed in with a password at `at`. */
function user(sid: string, at: number, token = "t"): User {
  return { access_token: token, expired: false, profile: { sub: "u1", sid, auth_time: at } } as unknown as User;
}

// this tab signed in to session s1 with its own password (prompt=login)
beforeEach(() => {
  noteSignIn(user("s1", 100));
});

function manager() {
  return {
    getUser: vi.fn(() => Promise.resolve(user("s1", 100))),
    removeUser: vi.fn(() => Promise.resolve()),
    signinRedirect: vi.fn(() => Promise.resolve()),
    signinSilent: vi.fn(() => Promise.resolve(null)),
  };
}

function api(answer: () => Promise<unknown>): Api {
  return { get: <T,>() => answer() as Promise<T>, post: () => Promise.reject(new Error("no")), put: () => Promise.reject(new Error("no")) };
}

describe("D-14.19: staff sign-in only", () => {
  it("signs a trader's login out of the back office and says why", async () => {
    const m = manager();
    const provider = authProvider(m as unknown as UserManager, api(() => Promise.reject(new ApiError(403, "not_staff", "this sign-in is not a staff login"))));
    await expect(provider.checkAuth({})).rejects.toThrow("not a staff login");
    expect(m.removeUser).toHaveBeenCalled();
    expect(refusedSignIn()).toBe("not_staff");
  });

  it("keeps a staff login, and a refusal of another kind is not a sign-out", async () => {
    const m = manager();
    await authProvider(m as unknown as UserManager, api(() => Promise.resolve({ access: { permissions: [] } }))).checkAuth({});
    const screening = authProvider(m as unknown as UserManager, api(() => Promise.reject(new ApiError(403, "screening_required", "screening"))));
    await screening.checkAuth({});
    expect(m.removeUser).not.toHaveBeenCalled();
  });

  it("always asks for the password at the back office", async () => {
    const m = manager();
    await authProvider(m as unknown as UserManager, api(() => Promise.resolve({}))).login({});
    expect(m.signinRedirect).toHaveBeenCalledWith(expect.objectContaining({ prompt: "login" }));
    expect(refusedSignIn()).toBeNull();
  });
});

describe("a sign-in the API does not accept is explained, never a silent return", () => {
  it("signs out and says why: no second factor, a refused token, the API down", async () => {
    const cases: [Error, RegExp][] = [
      [new StepUpRequired("mfa_required", "staff sign in with a second factor"), /no second factor/],
      [new ApiError(401, null, "invalid token"), /did not accept this sign-in \(invalid token\).*OIDC_ISSUER/],
      [new ApiError(502, "unreachable", "the API did not answer (502 Bad Gateway)"), /could not reach the API/],
      [new TypeError("Failed to fetch"), /network error/],
    ];
    for (const [error, words] of cases) {
      const m = manager();
      await expect(authProvider(m as unknown as UserManager, api(() => Promise.reject(error))).checkAuth({})).rejects.toThrow("sign-in not accepted");
      expect(m.removeUser).toHaveBeenCalled();
      expect(signInProblem()).toMatch(words);
      expect(problemText(error)).toMatch(words);
    }
    const m = manager();
    await authProvider(m as unknown as UserManager, api(() => Promise.resolve({}))).login({});
    expect(signInProblem()).toBeNull(); // cleared by the next sign-in
  });

  it("reads a proxy's error page as the API being down", async () => {
    const fetcher = vi.fn<typeof fetch>(() => Promise.resolve(new Response("Bad Gateway", { status: 502, statusText: "Bad Gateway" })));
    const failing = createApi("/api", () => Promise.resolve("t"), fetcher);
    await expect(failing.get("/staff/me")).rejects.toMatchObject({ status: 502, code: "unreachable" });
  });
});

describe("the reason survives the sign-out round trip (D-15.30 rehearsal)", () => {
  it("keeps why a sign-in was refused across the page reload of a Keycloak sign-out", async () => {
    // a first sign-in that only set up the authenticator app has no second
    // factor; the Office signs out through Keycloak, which reloads the page
    const m = manager();
    const refusedOnce = authProvider(m as unknown as UserManager, api(() => Promise.reject(new StepUpRequired("mfa_required", "staff sign in with a second factor"))));
    await expect(refusedOnce.checkAuth({})).rejects.toThrow("sign-in not accepted");
    expect(sessionStorage.getItem("pipridge.office.signInProblem")).toMatch(/no second factor.*set up the authenticator app/);
    vi.resetModules();
    const reloaded = await import("./auth");
    expect(reloaded.signInProblem()).toMatch(/no second factor/);
    await reloaded.authProvider(m as unknown as UserManager, api(() => Promise.resolve({}))).login({});
    expect(reloaded.signInProblem()).toBeNull();
    expect(sessionStorage.getItem("pipridge.office.signInProblem")).toBeNull();
  });

  it("explains a plain refusal that signs the Office out", async () => {
    const provider = authProvider(manager() as unknown as UserManager, api(() => Promise.resolve({})));
    await expect(provider.checkError(new ApiError(401, null, "invalid token"))).rejects.toThrow("signed out");
    expect(signInProblem()).toMatch(/did not accept this sign-in \(invalid token\)/);
  });
});

describe("a sign-in answer that cannot be redeemed", () => {
  it("explains a reused or old callback and keeps sign-ins open for 30 minutes", () => {
    expect(callbackProblemText(new Error("No matching state found in storage"))).toMatch(/reloaded or opened again.*30 minutes\. Sign in again\./);
    expect(callbackProblemText(new Error("invalid_grant"))).toBe("The sign-in could not be finished (invalid_grant). Sign in again.");
    noteCallbackProblem(new Error("No matching state found in storage"));
    expect(signInProblem()).toMatch(/could not be finished here/);
    expect(CALLBACK_MAX_AGE_S).toBe(1800);
    const settings = createManager("http://kc/realms/propfirm", "backoffice", "http://office").settings;
    expect(settings.staleStateAgeInSeconds).toBe(1800);
  });
});

describe("M14 (D-15.135): the Office reuses only its own tab's sign-in", () => {
  it("refuses a silent sign-in answered by another live session, in a new tab or after one", async () => {
    sessionStorage.clear(); // a new tab: no sign-in made here
    const m = { ...manager(), getUser: vi.fn(() => Promise.resolve(null)), signinSilent: vi.fn(() => Promise.resolve(user("s9", 50, "other"))) };
    expect(await tokenSource(m as unknown as UserManager)()).toBeNull();
    expect(m.removeUser).toHaveBeenCalled();
    await expect(authProvider(m as unknown as UserManager, api(() => Promise.resolve({}))).checkAuth({})).rejects.toThrow("not signed in");
    noteSignIn(user("s1", 100)); // this tab signed in to s1; s9 is still not it
    expect(await tokenSource(m as unknown as UserManager)()).toBeNull();
    expect(ownSignIn(user("s1", 200))).toBe(false); // the same session, signed in again elsewhere
  });

  it("keeps renewing its own session silently", async () => {
    sessionStorage.clear(); // drop any token kept from before
    const none = { ...manager(), getUser: vi.fn(() => Promise.resolve(null)) };
    expect(await tokenSource(none as unknown as UserManager)()).toBeNull();
    noteSignIn(user("s1", 100));
    const m = { ...manager(), getUser: vi.fn(() => Promise.resolve(null)), signinSilent: vi.fn(() => Promise.resolve(user("s1", 100, "renewed"))) };
    expect(await tokenSource(m as unknown as UserManager)()).toBe("renewed");
    expect(m.removeUser).not.toHaveBeenCalled();
  });

  it("keeps no record of a sign-in without a session id, and forgets it at sign-out", async () => {
    noteSignIn({ access_token: "t", expired: false, profile: { sub: "u1" } } as unknown as User);
    expect(ownSignIn(user("s1", 100))).toBe(false);
    noteSignIn(user("s1", 100));
    const m = { ...manager(), getUser: vi.fn(() => Promise.resolve(user("s1", 100))) };
    await authProvider(m as unknown as UserManager, api(() => Promise.resolve({}))).logout({});
    expect(ownSignIn(user("s1", 100))).toBe(false);
  });
});
