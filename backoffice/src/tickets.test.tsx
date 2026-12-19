import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { UserManager } from "oidc-client-ts";
import { AdminContext, testDataProvider } from "react-admin";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { recordHit, recordPath } from "./places";
import { screensFor } from "./screens";
import { disputeNote, encodeFile, type TicketDetail, type TicketRow, TicketsPage } from "./Tickets";

const ROW: TicketRow = {
  tkt: "TKT00000002",
  cif: "CIF00000001",
  category: "breach_dispute",
  subject: "The breach came from a price spike",
  acc: "ACC00000003",
  po: null,
  created_at: 1_793_491_200_000,
  last_at: 1_793_491_260_000,
  status: "pending",
  dispute: "open",
  assignee: null,
};

const DETAIL: TicketDetail = {
  ...ROW,
  appeal_until: null,
  appealable: false,
  messages: [{ id: 1, from: "trader", author: "CIF00000001", body: "The price jumped.", at: ROW.created_at, files: [{ id: 5, name: "spike.png", mime: "image/png", size: 2048 }] }],
  steps: [],
};

function page(api: Api, path = "/tickets") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <TicketsPage />
        </BackOfficeContext.Provider>
      </AdminContext>
    </MemoryRouter>,
  );
}

describe("support tickets (rule AC21)", () => {
  it("is a screen for staff who read records whole, and TKT opens a ticket", () => {
    expect(screensFor(["staff.view"]).has("tickets")).toBe(true);
    expect(screensFor(["staff.view_masked"]).has("tickets")).toBe(false);
    expect(recordPath("TKT00000002")).toBe("/tickets?open=TKT00000002");
    expect(recordHit("tkt00000002", new Set(["tickets"]))?.label).toBe("Support ticket TKT00000002");
    expect(recordHit("TKT00000002", new Set())).toBeNull();
  });

  it("names the desk that decides each step", () => {
    expect(disputeNote(null, "technical")).toBeNull();
    expect(disputeNote("open", "payout_dispute")).toContain("payouts specialist");
    expect(disputeNote("appealed", "breach_dispute")).toContain("risk team lead");
  });

  it("sends a file as base64", async () => {
    const file = new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], "a.png", { type: "image/png" });
    expect(await encodeFile(file)).toEqual({ name: "a.png", data: "iVBORw==" });
  });

  it("lists the pending queue, then decides a dispute with a rationale", async () => {
    const asked: string[] = [];
    const posted: [string, unknown][] = [];
    const api: Api = {
      get: <T,>(path: string) => {
        asked.push(path);
        return Promise.resolve((path.startsWith("/staff/tickets/") ? DETAIL : [ROW]) as T);
      },
      post: <T,>(path: string, body: unknown) => {
        posted.push([path, body]);
        return Promise.resolve({} as T);
      },
      put: () => Promise.reject(new Error("no")),
    };
    page(api);
    fireEvent.click(await screen.findByText("TKT00000002"));
    expect(asked[0]).toBe("/staff/tickets?status=pending");
    expect(await screen.findByText(/Waiting for a decision by a risk specialist/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "spike.png (2 KB)" })).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Rationale for the trader"), { target: { value: "The price was the platform price." } });
    fireEvent.click(screen.getByRole("button", { name: "Decide" }));
    await waitFor(() => {
      expect(posted[0]).toEqual(["/staff/tickets/TKT00000002/decision", { outcome: "upheld", rationale: "The price was the platform price." }]);
    });
  });

  it("says which files were left out past the third, instead of dropping them silently (L32)", async () => {
    const api: Api = {
      get: <T,>(path: string) => Promise.resolve((path.startsWith("/staff/tickets/") ? DETAIL : [ROW]) as T),
      post: () => Promise.resolve({} as never),
      put: () => Promise.reject(new Error("no")),
    };
    page(api);
    fireEvent.click(await screen.findByText("TKT00000002"));
    const input = await screen.findByLabelText("Attach files");
    const files = ["a.png", "b.png", "c.png", "d.png"].map((name) => new File(["x"], name, { type: "image/png" }));
    fireEvent.change(input, { target: { files } });
    expect(await screen.findByText(/d\.png not attached/)).toBeTruthy();
    expect(screen.getByText(/Chosen: a\.png/).textContent).not.toContain("d.png");
  });
});
