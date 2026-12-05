import { render, screen, waitFor } from "@testing-library/react";
import type { UserManager } from "oidc-client-ts";
import { AuthProvider, useAuth } from "./AuthProvider";
import { createManager } from "./session";

function Status() {
  const auth = useAuth();
  return <p data-testid="status">{auth.status}</p>;
}

describe("a sign-in answer that cannot be redeemed", () => {
  it("leaves a reused callback for the home page and tries the Keycloak session", async () => {
    window.history.pushState({}, "", "/callback?state=old&code=x");
    const silent = vi.fn(() => Promise.reject(new Error("login_required")));
    const manager = {
      signinRedirectCallback: vi.fn(() => Promise.reject(new Error("No matching state found in storage"))),
      getUser: vi.fn(() => Promise.resolve(null)),
      signinSilent: silent,
      events: { addUserLoaded: vi.fn(), addUserUnloaded: vi.fn(), removeUserLoaded: vi.fn(), removeUserUnloaded: vi.fn(), addAccessTokenExpired: vi.fn(), removeAccessTokenExpired: vi.fn(), addSilentRenewError: vi.fn(), removeSilentRenewError: vi.fn() },
    } as unknown as UserManager;
    render(<AuthProvider manager={manager}><Status /></AuthProvider>);
    await waitFor(() => {
      expect(screen.getByTestId("status")).toHaveTextContent("anonymous");
    });
    expect(window.location.pathname).toBe("/");
    expect(silent).toHaveBeenCalled();
  });

  it("keeps a sign-in open as long as Keycloak's login timeout", () => {
    expect(createManager("http://kc/realms/r", "portal", "http://p").settings.staleStateAgeInSeconds).toBe(1800);
  });
});
