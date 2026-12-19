import { clearLanding, storedLanding } from "./landing";
import { clearRef, storedRef } from "./referral";
import { choose, CHOICE_VERSION, forgetChoice, hasPending, keepPending, saveChoice, startTracking, storedChoice, storedDays } from "./tracking";

const OWN = ["pipridge.example", "auth.pipridge.example"];
const NOW = 1_765_500_000_000;
const DAY = 86_400_000;
const TAGGED = "?utm_source=google&utm_medium=cpc&ref=abcd2345";

describe("consent before keeping where a visit came from (D-15.58)", () => {
  afterEach(() => {
    clearLanding();
    clearRef();
    forgetChoice();
    startTracking("", "", OWN, NOW); // no page held for the next test
  });

  it("keeps nothing until the engine or the visitor says so", () => {
    startTracking(TAGGED, "https://www.google.com/", OWN, NOW);
    expect(hasPending()).toBe(true);
    expect(storedLanding()).toBeNull();
    expect(storedRef()).toBeNull();
    expect(sessionStorage.length).toBe(0);
    expect(localStorage.length).toBe(0);
  });

  it("keeps what the page held when the visitor is not asked", () => {
    startTracking(TAGGED, "", OWN, NOW);
    keepPending();
    expect(storedLanding()).toEqual({ source: "google", medium: "cpc" });
    expect(storedRef()).toBe("ABCD2345");
    expect(hasPending()).toBe(false);
    expect(storedChoice(NOW)).toBeNull(); // no choice is invented for them
  });

  it("keeps it on Allow and remembers the choice", () => {
    startTracking(TAGGED, "", OWN, NOW);
    choose("allow", NOW, 180);
    expect(storedLanding()).toEqual({ source: "google", medium: "cpc" });
    expect(storedRef()).toBe("ABCD2345");
    expect(storedChoice(NOW)).toBe("allow");
    expect(storedDays(NOW)).toBe(180);
  });

  it("keeps nothing on Decline, and the order counts as direct", () => {
    startTracking(TAGGED, "", OWN, NOW);
    choose("decline", NOW, 180);
    expect(storedLanding()).toBeNull();
    expect(storedRef()).toBeNull();
    expect(storedChoice(NOW)).toBe("decline");
  });

  it("follows an earlier choice at once, with no question", () => {
    saveChoice("allow", NOW, 180);
    startTracking(TAGGED, "", OWN, NOW + DAY);
    expect(hasPending()).toBe(false);
    expect(storedRef()).toBe("ABCD2345");
    clearLanding();
    clearRef();
    saveChoice("decline", NOW, 180);
    startTracking(TAGGED, "", OWN, NOW + DAY);
    expect(hasPending()).toBe(false);
    expect(storedLanding()).toBeNull();
    expect(storedRef()).toBeNull();
  });

  it("asks again when the choice has run out or its wording changed", () => {
    saveChoice("decline", NOW, 30);
    expect(storedChoice(NOW + 30 * DAY - 1)).toBe("decline");
    expect(storedChoice(NOW + 30 * DAY)).toBeNull();
    startTracking(TAGGED, "", OWN, NOW + 30 * DAY);
    expect(hasPending()).toBe(true);
    localStorage.setItem("pipridge.tracking", JSON.stringify({ choice: "allow", version: CHOICE_VERSION + 1, days: 30, until: NOW + DAY }));
    expect(storedChoice(NOW)).toBeNull();
  });

  it("ignores a choice it did not write", () => {
    for (const text of ["not json", "null", JSON.stringify({ choice: "yes", version: CHOICE_VERSION, days: 30, until: NOW + DAY }), JSON.stringify({ choice: "allow", version: CHOICE_VERSION, days: 0, until: NOW + DAY })]) {
      localStorage.setItem("pipridge.tracking", text);
      expect(storedChoice(NOW)).toBeNull();
    }
  });

  it("asks nothing when the page has nothing to keep", () => {
    startTracking("", "https://pipridge.example/shop", OWN, NOW);
    expect(hasPending()).toBe(false);
    startTracking("?ref=bad", "", OWN, NOW);
    expect(hasPending()).toBe(false);
  });

  it("keeps no empty landing, so a later tagged page in the session still counts (L18)", () => {
    saveChoice("allow", NOW, 180);
    startTracking("", "https://pipridge.example/shop", OWN, NOW);
    expect(sessionStorage.length).toBe(0);
    startTracking(TAGGED, "", OWN, NOW);
    expect(storedLanding()).toEqual({ source: "google", medium: "cpc" });
    expect(storedRef()).toBe("ABCD2345");
  });

  it("drops what an earlier Allow kept when the visitor changes to Decline", () => {
    startTracking(TAGGED, "", OWN, NOW);
    choose("allow", NOW, 180);
    choose("decline", NOW + DAY, 180);
    expect(storedLanding()).toBeNull();
    expect(storedRef()).toBeNull();
    expect(storedChoice(NOW + DAY)).toBe("decline");
  });
});
