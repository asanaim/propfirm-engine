import { screen, within } from "@testing-library/react";
import { OPEN } from "../components/SiteStatus";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { INFO_PAGES, InfoPage } from "./InfoPages";

const payouts = {
  fields: { heading: "How payouts work", lead: "You keep 80% to start." },
  items: [
    { title: "How much", text: "At least <b>$50</b>." },
    { title: "Who approves it", text: "Two people." },
  ],
};

describe("the About and payouts pages (rule AC07, D-15.40)", () => {
  it("shows the section the site serves, as plain text", async () => {
    renderWith(<InfoPage section="payouts" />, fakeAuth({ status: "anonymous", session: null }), fakeFetch([["GET", "/site", 200, { payouts }]]));
    expect(await screen.findByRole("heading", { level: 1, name: "How payouts work" })).toBeInTheDocument();
    expect(screen.getByText("You keep 80% to start.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Who approves it" })).toBeInTheDocument();
    expect(screen.getByText("At least <b>$50</b>.")).toBeInTheDocument();
  });

  it("says so when the site has no such page", async () => {
    renderWith(<InfoPage section="about" />, fakeAuth(), fakeFetch([["GET", "/site", 200, { payouts }]]));
    expect(await screen.findByText("This page does not exist.")).toBeInTheDocument();
  });

  it("is linked from every page's footer", async () => {
    window.matchMedia = vi.fn(() => ({ matches: false }) as MediaQueryList);
    const { Layout } = await import("../components/Layout");
    renderWith(<Layout>x</Layout>, fakeAuth(), fakeFetch([["GET", "/site/status", 200, OPEN], ["GET", "/site", 200, {}]]));
    const footer = screen.getByRole("contentinfo");
    expect(within(footer).getByRole("link", { name: "About us" })).toHaveAttribute("href", "/about");
    expect(within(footer).getByRole("link", { name: "How payouts work" })).toHaveAttribute("href", "/how-payouts-work");
  });

  it("lives at addresses the trader's own payouts page does not use", () => {
    expect(INFO_PAGES).toEqual({ "/about": "about", "/how-payouts-work": "payouts" });
  });
});
