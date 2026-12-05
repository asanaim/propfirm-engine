import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { applyLanguage, ENGLISH, LANGUAGE_KEY, pick, translator } from "../lib/i18n";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { LanguagePicker, LanguageProvider, useT } from "./Language";

const OFFERED = [
  ENGLISH,
  { code: "bn", native: "বাংলা", direction: "ltr" as const },
  { code: "ur", native: "اردو", direction: "rtl" as const },
];

function Shown() {
  const t = useT();
  return (
    <p data-testid="shown">
      {t("Sign in")} | {t("Trading conditions change from {when} UTC:", { when: "2026-12-10 17:00" })}
    </p>
  );
}

describe("languages (rule AC18)", () => {
  afterEach(() => {
    window.localStorage.clear();
    applyLanguage(ENGLISH);
  });

  it("translates, falls back to the English, and fills placeholders", () => {
    const t = translator({ "Sign in": "সাইন ইন", "From {when}": "{when} থেকে" });
    expect(t("Sign in")).toBe("সাইন ইন");
    expect(t("Sign out")).toBe("Sign out");
    expect(t("From {when}", { when: "today" })).toBe("today থেকে");
    expect(t("From {when}")).toBe("{when} থেকে");
    expect(t("toString")).toBe("toString"); // not an inherited property
  });

  it("keeps a sentence with a link whole, the link where the translation puts it", () => {
    const t = translator({ "See {link} for more.": "আরও জানতে {link} দেখুন।" });
    const { container } = render(<p>{t("See {link} for more.", { link: <a href="/x">Rules</a> })}</p>);
    expect(container.textContent).toBe("আরও জানতে Rules দেখুন।");
    expect(container.querySelector("a")?.getAttribute("href")).toBe("/x");
    const english = translator({});
    const shown = render(<p>{english("Fees {fee}{note}", { fee: "$5", note: false })}</p>);
    expect(shown.container.textContent).toBe("Fees $5"); // false renders nothing
    expect(english("{constructor} x", { y: "1" })).toBe("{constructor} x");
  });

  it("picks the earlier choice, then the browser's language, then English", () => {
    expect(pick(OFFERED, "ur", ["bn-BD"]).code).toBe("ur");
    expect(pick(OFFERED, "fr", ["bn-BD", "en"]).code).toBe("bn");
    expect(pick(OFFERED, null, ["fr-FR"]).code).toBe("en");
    expect(pick([ENGLISH], "bn", ["bn"]).code).toBe("en"); // switched off since
  });

  it("shows no picker while English is the only language", async () => {
    const fetcher = fakeFetch([["GET", "/site/languages", 200, [ENGLISH]]]);
    renderWith(<LanguageProvider><LanguagePicker /><Shown /></LanguageProvider>, fakeAuth({ status: "anonymous" }), fetcher);
    await waitFor(() => {
      expect(fetcher).toHaveBeenCalled();
    });
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.getByTestId("shown")).toHaveTextContent("Sign in | Trading conditions change from 2026-12-10 17:00 UTC:");
  });

  it("switches language, remembers it, and sets the page's direction", async () => {
    const fetcher = fakeFetch([
      ["GET", "/site/languages", 200, OFFERED],
      ["GET", "/site/languages/ur", 200, { code: "ur", direction: "rtl", texts: { "Sign in": "سائن ان" } }],
    ]);
    renderWith(<LanguageProvider><LanguagePicker /><Shown /></LanguageProvider>, fakeAuth({ status: "anonymous" }), fetcher);
    const picker = await screen.findByRole("combobox");
    fireEvent.change(picker, { target: { value: "ur" } });
    await waitFor(() => {
      expect(screen.getByTestId("shown")).toHaveTextContent("سائن ان | Trading conditions change from 2026-12-10 17:00 UTC:");
    });
    expect(document.documentElement.dir).toBe("rtl");
    expect(document.documentElement.lang).toBe("ur");
    expect(window.localStorage.getItem(LANGUAGE_KEY)).toBe("ur");
  });

  it("stays in English when a translation cannot be read", async () => {
    window.localStorage.setItem(LANGUAGE_KEY, "bn");
    const fetcher = fakeFetch([["GET", "/site/languages", 200, OFFERED]]); // no /site/languages/bn
    renderWith(<LanguageProvider><Shown /></LanguageProvider>, fakeAuth({ status: "anonymous" }), fetcher);
    await waitFor(() => {
      expect(document.documentElement.lang).toBe("bn");
    });
    expect(screen.getByTestId("shown")).toHaveTextContent("Sign in |");
  });
});
