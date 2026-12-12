import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { ApiTokensCard, type ApiToken } from "./TraderPages";

const DAY = 86_400_000;
const LIMITS = { on: true, max_tokens: 5, days: 90, per_minute: 60 };
const OLD: ApiToken = {
  tok: "TOK00000001",
  name: "old bot",
  hint: "pip_aBcD",
  created_at: Date.UTC(2026, 10, 1),
  expires_at: Date.UTC(2026, 10, 1) + 90 * DAY,
  revoked_at: null,
  last_used_day: null,
  state: "active",
};
const MADE_TOKEN = "pip_" + "Z".repeat(43);

describe("API tokens on the profile page (D-15.65)", () => {
  it("makes a token, shows it once, and revokes one", async () => {
    const made: ApiToken = { ...OLD, tok: "TOK00000002", name: "new bot", hint: MADE_TOKEN.slice(0, 8) };
    const fetcher = fakeFetch([
      ["GET", "/me/api-tokens", 200, { ...LIMITS, tokens: [OLD] }],
      ["POST", "/me/api-tokens", 201, { ...made, token: MADE_TOKEN }],
      ["POST", "/me/api-tokens/TOK00000001/revoke", 200, { ...OLD, state: "revoked", revoked_at: 1, revoked: true }],
    ]);
    renderWith(<ApiTokensCard />, fakeAuth(), fetcher);
    expect(await screen.findByText("old bot")).toBeInTheDocument();
    expect(screen.getByText(/It cannot trade, pay or change anything/)).toBeInTheDocument();
    expect(screen.getByText(/lasts 90 days, makes up to 60 requests a minute/)).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("Token name"), "new bot");
    await userEvent.click(screen.getByRole("button", { name: "Make a token" }));
    expect(await screen.findByText(MADE_TOKEN)).toBeInTheDocument();
    expect(screen.getByText("Copy your token now. It is not shown again.")).toBeInTheDocument();
    const post = fetcher.mock.calls.find(([url, init]) => init?.method === "POST" && url === "/api/me/api-tokens");
    expect(JSON.parse(post?.[1]?.body as string)).toEqual({ name: "new bot" });
    expect(screen.getByRole("button", { name: "Copy token" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByText(MADE_TOKEN)).not.toBeInTheDocument(); // gone for good

    expect(screen.getAllByRole("button", { name: "Revoke" })).toHaveLength(2);
    const old = screen.getByText("old bot").closest("li");
    if (old === null) throw new Error("no row for the old token");
    await userEvent.click(within(old).getByRole("button", { name: "Revoke" }));
    await waitFor(() => {
      expect(screen.getAllByRole("button", { name: "Revoke" })).toHaveLength(1);
    });
    expect(within(old).getByText("Revoked")).toBeInTheDocument();
    const revoke = fetcher.mock.calls.find(([url]) => url === "/api/me/api-tokens/TOK00000001/revoke");
    expect(revoke?.[1]?.method).toBe("POST");
  });

  it("says when the trader holds the most tokens allowed", async () => {
    const fetcher = fakeFetch([
      ["GET", "/me/api-tokens", 200, { ...LIMITS, max_tokens: 1, tokens: [OLD] }],
      ["POST", "/me/api-tokens", 409, { detail: { code: "too_many", message: "no" } }],
    ]);
    renderWith(<ApiTokensCard />, fakeAuth(), fetcher);
    await userEvent.type(await screen.findByLabelText("Token name"), "second");
    await userEvent.click(screen.getByRole("button", { name: "Make a token" }));
    expect(await screen.findByText("You hold 1 live tokens, the most allowed. Revoke one first.")).toBeInTheDocument();
  });

  it("is not shown while the API is switched off", async () => {
    const fetcher = fakeFetch([["GET", "/me/api-tokens", 200, { ...LIMITS, on: false, tokens: [] }]]);
    const { container } = renderWith(<ApiTokensCard />, fakeAuth(), fetcher);
    await waitFor(() => {
      expect(fetcher).toHaveBeenCalled();
    });
    await act(async () => {
      await new Promise((done) => setTimeout(done, 10));
    });
    expect(container).toBeEmptyDOMElement();
  });
});
