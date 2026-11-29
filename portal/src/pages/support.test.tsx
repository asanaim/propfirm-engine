import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { Me } from "../api/types";
import { encodeFile } from "../lib/files";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { stateText, SupportPage, targetLabel, type TicketDetail, TicketPage } from "./SupportPage";

const ME: Me = {
  cif: "CIF00000001",
  email: "ada@example.com",
  full_name: "Ada Trader",
  date_of_birth: "1990-05-17",
  residence_country: "DE",
  status: "active",
  created_at: 0,
  accounts: [],
  orders: [],
  progressions: [],
  onboardings: [],
};

const DECIDED: TicketDetail = {
  tkt: "TKT00000002",
  category: "breach_dispute",
  subject: "Price spike",
  acc: "ACC00000003",
  po: null,
  created_at: 0,
  last_at: 1,
  status: "answered",
  dispute: "decided",
  appeal_until: Date.UTC(2026, 11, 20),
  appealable: true,
  messages: [
    { id: 1, from: "trader", author: "you", body: "The price jumped.", at: 0, files: [] },
    { id: 2, from: "staff", author: "pipridge support", body: "Decision: upheld.\n\nThe price was the platform price.", at: 1, files: [{ id: 7, name: "feed.pdf", mime: "application/pdf", size: 900 }] },
  ],
  steps: [{ kind: "decided", at: 1, outcome: "upheld" }],
};

describe("support (rule AC21)", () => {
  it("says where a ticket stands in plain words", () => {
    expect(stateText({ status: "pending", dispute: null })).toBe("Waiting for us");
    expect(stateText({ status: "answered", dispute: "appealed" })).toBe("Appeal in review");
    expect(targetLabel({ category: "payout_dispute", acc: "ACC00000002", po: "PO00000004", until: Date.UTC(2026, 11, 1) })).toMatch(/^Payout PO00000004 on ACC00000002, until/);
  });

  it("sends a file as base64", async () => {
    const file = new File([new Uint8Array([0x25, 0x50, 0x44, 0x46])], "a.pdf");
    expect(await encodeFile(file)).toEqual({ name: "a.pdf", data: "JVBERg==" });
  });

  it("disputes a breach only when one can be disputed", async () => {
    const fetcher = fakeFetch([
      ["GET", "/me", 200, ME],
      ["GET", "/me/tickets", 200, []],
      ["GET", "/me/tickets/disputable", 200, [{ category: "breach_dispute", acc: "ACC00000003", until: Date.UTC(2026, 11, 20) }]],
      ["POST", "/me/tickets", 201, { tkt: "TKT00000002" }],
    ]);
    renderWith(<SupportPage />, fakeAuth(), fetcher);
    await userEvent.selectOptions(await screen.findByLabelText("Category"), "payout_dispute");
    expect(screen.getByText(/No denied payout of yours can be disputed now/)).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Category"), "breach_dispute");
    expect(screen.getByLabelText("Breached account")).toHaveDisplayValue(/Breach of ACC00000003/);
    await userEvent.type(screen.getByLabelText("Subject"), "Price spike");
    await userEvent.type(screen.getByLabelText("Message"), "The price jumped.");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => {
      const sent = fetcher.mock.calls.find(([, init]) => init?.method === "POST");
      expect(JSON.parse(sent?.[1]?.body as string)).toEqual({ category: "breach_dispute", subject: "Price spike", body: "The price jumped.", files: [], acc: "ACC00000003" });
    });
  });

  it("shows the thread from the firm and appeals a decision once", async () => {
    const fetcher = fakeFetch([
      ["GET", "/me", 200, ME],
      ["GET", "/me/tickets/TKT00000002", 200, DECIDED],
      ["POST", "/me/tickets/TKT00000002/appeal", 200, { tkt: "TKT00000002", dispute: "appealed" }],
    ]);
    renderWith(<TicketPage tkt="TKT00000002" />, fakeAuth(), fetcher);
    expect(await screen.findByText(/The price was the platform price/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "feed.pdf" })).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Why the decision should change"), "The feed shows a spike.");
    await userEvent.click(screen.getByRole("button", { name: "Appeal" }));
    await waitFor(() => {
      expect(fetcher.mock.calls.some(([path, init]) => path === "/api/me/tickets/TKT00000002/appeal" && init?.method === "POST")).toBe(true);
    });
  });
});
