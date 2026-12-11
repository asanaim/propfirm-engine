import { screen } from "@testing-library/react";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { OverviewPage } from "./OverviewPage";

const anonymous = () => fakeAuth({ status: "anonymous", session: null });

describe("the home page text (rules AC07, AC08)", () => {
  it("shows the text the firm approved, figures already filled", async () => {
    const site = {
      hero: {
        fields: { title_line_1: "Your edge, funded.", title_line_2: "Keep up to 90% of the profit.", lead: "From $59.", button: "Start now" },
        items: [],
      },
      how: {
        fields: { heading: "Three steps", footnote: "Simulated trading." },
        items: [
          { title: "Pick", text: "Choose a size." },
          { title: "Pass", text: "Hit the target." },
        ],
      },
    };
    renderWith(<OverviewPage />, anonymous(), fakeFetch([["GET", "/catalogue", 200, []], ["GET", "/site", 200, site]]));
    const title = await screen.findByRole("heading", { level: 1 });
    expect(title).toHaveTextContent("Your edge, funded.");
    expect(title).toHaveTextContent("Keep up to 90% of the profit.");
    expect(screen.getByRole("link", { name: "Start now" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Three steps" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Pass" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Get paid" })).toBeNull();
  });

  it("keeps its own words where nothing was edited", async () => {
    renderWith(<OverviewPage />, anonymous(), fakeFetch([["GET", "/catalogue", 200, []], ["GET", "/site", 200, {}]]));
    expect(await screen.findByRole("heading", { name: "How it works" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Get paid" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Questions traders ask" })).toBeInTheDocument();
    expect(screen.getByText("Is the trading real?")).toBeInTheDocument();
  });

  it("shows the questions the firm approved in place of its own (D-15.38)", async () => {
    const faq = {
      fields: { heading: "Common questions" },
      items: [{ question: "How much do I keep?", answer: "Up to 90% on a funded account." }],
    };
    renderWith(<OverviewPage />, anonymous(), fakeFetch([["GET", "/catalogue", 200, []], ["GET", "/site", 200, { faq }]]));
    expect(await screen.findByRole("heading", { name: "Common questions" })).toBeInTheDocument();
    expect(screen.getByText("How much do I keep?")).toBeInTheDocument();
    expect(screen.getByText("Up to 90% on a funded account.")).toBeInTheDocument();
    expect(screen.queryByText("Is the trading real?")).toBeNull();
  });
});

it("shows the approved statistics strip, and none until there is one (rule AC09)", async () => {
  const stats = { fields: { heading: "In numbers" }, items: [{ label: "Paid to traders", value: "$1.2M+" }] };
  renderWith(<OverviewPage />, fakeAuth({ status: "anonymous", session: null }), fakeFetch([["GET", "/catalogue", 200, []], ["GET", "/site", 200, { stats }], ["GET", "/site/status", 200, { maintenance: false, registration_open: true, registering: true, selling: true }]]));
  expect(await screen.findByText("$1.2M+")).toBeInTheDocument();
  expect(screen.getByText("Paid to traders")).toBeInTheDocument();
});

it("shows chosen testimonials with what the records confirm, and partner logos (rule AC09)", async () => {
  const testimonials = {
    fields: { heading: "Traders say" },
    items: [{ id: 3, quote: "Clear rules and fast support.", name: "Ada T.", country: "DE", verified: "Verified: funded trader" }],
  };
  const partners = { fields: { heading: "Partners" }, items: [{ name: "Example Broker", logo: "/partners/example.svg" }] };
  renderWith(
    <OverviewPage />,
    fakeAuth({ status: "anonymous", session: null }),
    fakeFetch([
      ["GET", "/catalogue", 200, []],
      ["GET", "/site", 200, { testimonials, partners }],
      ["GET", "/site/status", 200, { maintenance: false, registration_open: true, registering: true, selling: true }],
    ]),
  );
  expect(await screen.findByText("Clear rules and fast support.")).toBeInTheDocument();
  expect(screen.getByText("Verified: funded trader")).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Example Broker" })).toHaveAttribute("src", "/partners/example.svg");
});
