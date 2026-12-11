import { captureLanding, clearLanding, landingOf, storedLanding } from "./landing";

const OWN = ["pipridge.example", "auth.pipridge.example"];

describe("where a visit came from (D-15.52)", () => {
  afterEach(() => {
    clearLanding();
  });

  it("reads the link tags and another site's host", () => {
    expect(landingOf("?utm_source=Google&utm_medium=cpc&utm_campaign=Black%20Friday", "https://www.google.com/search?q=x", OWN)).toEqual({
      source: "Google",
      medium: "cpc",
      campaign: "Black Friday",
      referrer_host: "www.google.com",
    });
    expect(landingOf("", "", OWN)).toEqual({});
    expect(landingOf("?utm_source=%20%20", "not a url", OWN)).toEqual({});
  });

  it("never counts this site or its sign-in server as the referrer", () => {
    expect(landingOf("", "https://pipridge.example/shop", OWN)).toEqual({});
    expect(landingOf("", "https://AUTH.pipridge.example/realms/x", OWN)).toEqual({});
  });

  it("cuts long values to what the API takes", () => {
    expect(landingOf(`?utm_campaign=${"a".repeat(300)}`, "", OWN).campaign).toHaveLength(256);
  });

  it("keeps the first page of the session", () => {
    expect(storedLanding()).toBeNull();
    captureLanding("?utm_source=newsletter&utm_medium=email", "", OWN);
    captureLanding("?utm_source=other", "https://auth.example/", OWN); // back from sign in
    expect(storedLanding()).toEqual({ source: "newsletter", medium: "email" });
  });

  it("keeps an empty landing so a later page does not replace it", () => {
    captureLanding("", "", OWN);
    captureLanding("?utm_source=later", "", OWN);
    expect(storedLanding()).toBeNull();
  });

  it("ignores what it did not write", () => {
    sessionStorage.setItem("pipridge.landing", "not json");
    expect(storedLanding()).toBeNull();
    sessionStorage.setItem("pipridge.landing", JSON.stringify({ source: 5, medium: "email", x: "y" }));
    expect(storedLanding()).toEqual({ medium: "email" });
  });
});
