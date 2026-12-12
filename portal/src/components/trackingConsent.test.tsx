import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { clearLanding, storedLanding } from "../lib/landing";
import { clearRef, storedRef } from "../lib/referral";
import { forgetChoice, hasPending, saveChoice, startTracking, storedChoice } from "../lib/tracking";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { TrackingConsent } from "./TrackingConsent";

const OWN = ["pipridge.example"];
const NOW = 1_765_500_000_000;
const TAGGED = "?utm_source=google&ref=abcd2345";
const now = () => NOW;

function show(fetcher: typeof fetch) {
  return renderWith(<TrackingConsent now={now} />, fakeAuth({ status: "anonymous", session: null }), fetcher);
}

describe("the tracking consent banner (D-15.58)", () => {
  afterEach(() => {
    clearLanding();
    clearRef();
    forgetChoice();
    startTracking("", "", OWN, NOW);
  });

  it("asks an EU or UK visitor and keeps nothing until Allow", async () => {
    startTracking(TAGGED, "", OWN, NOW);
    show(fakeFetch([["GET", "/site/tracking", 200, { ask: true, remember_days: 90 }]]));
    const region = await screen.findByRole("region", { name: "Tracking choices" });
    expect(region).toHaveTextContent("Nothing is kept unless you allow it");
    expect(storedLanding()).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Allow" }));
    expect(screen.queryByRole("region")).toBeNull();
    expect(storedLanding()).toEqual({ source: "google" });
    expect(storedRef()).toBe("ABCD2345");
    expect(storedChoice(NOW + 89 * 86_400_000)).toBe("allow");
    expect(storedChoice(NOW + 90 * 86_400_000)).toBeNull();
  });

  it("keeps nothing on Decline", async () => {
    startTracking(TAGGED, "", OWN, NOW);
    show(fakeFetch([["GET", "/site/tracking", 200, { ask: true, remember_days: 180 }]]));
    await userEvent.click(await screen.findByRole("button", { name: "Decline" }));
    expect(storedLanding()).toBeNull();
    expect(storedRef()).toBeNull();
    expect(storedChoice(NOW)).toBe("decline");
  });

  it("asks nothing of a visitor elsewhere and keeps it as before", async () => {
    startTracking(TAGGED, "", OWN, NOW);
    show(fakeFetch([["GET", "/site/tracking", 200, { ask: false, remember_days: 180 }]]));
    await waitFor(() => {
      expect(storedRef()).toBe("ABCD2345");
    });
    expect(storedLanding()).toEqual({ source: "google" });
    expect(screen.queryByRole("region")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("asks when the engine cannot say", async () => {
    startTracking(TAGGED, "", OWN, NOW);
    show(fakeFetch([["GET", "/site/tracking", 503, { detail: "down" }]]));
    expect(await screen.findByRole("region", { name: "Tracking choices" })).toBeInTheDocument();
    expect(storedLanding()).toBeNull();
    expect(hasPending()).toBe(true);
  });

  it("asks nothing, and fetches nothing, when the page has nothing to keep", async () => {
    startTracking("", "", OWN, NOW);
    const fetcher = fakeFetch([]);
    show(fetcher);
    await act(async () => {
      await Promise.resolve();
    });
    expect(fetcher).not.toHaveBeenCalled();
    expect(screen.queryByRole("region")).toBeNull();
  });

  it("lets a visitor who chose change their mind from the footer", async () => {
    saveChoice("allow", NOW, 180);
    startTracking(TAGGED, "", OWN, NOW);
    expect(storedRef()).toBe("ABCD2345");
    const fetcher = fakeFetch([]);
    show(fetcher);
    await userEvent.click(screen.getByRole("button", { name: "Tracking choices" }));
    expect(screen.getByText("Your current choice: Allow.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Decline" }));
    expect(storedRef()).toBeNull();
    expect(storedLanding()).toBeNull();
    expect(storedChoice(NOW)).toBe("decline");
    expect(fetcher).not.toHaveBeenCalled();
  });
});
