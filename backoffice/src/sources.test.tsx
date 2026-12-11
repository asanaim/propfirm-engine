import { render, screen, within } from "@testing-library/react";
import type { UserManager } from "oidc-client-ts";
import { AdminContext, testDataProvider } from "react-admin";
import { describe, expect, it } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { byChannel, channelLabel, paidShare, SalesBySource, type SourceRow } from "./Sources";

const ROWS: SourceRow[] = [
  { channel: "partner", partner: "AB23CD45", source: "youtube", campaign: "dec", placed: 4, paid: 3, paid_cents: 16_500 },
  { channel: "search", partner: null, source: null, campaign: null, placed: 5, paid: 2, paid_cents: 11_000 },
  { channel: "partner", partner: "ZZ23CD45", source: null, campaign: null, placed: 1, paid: 0, paid_cents: 0 },
  { channel: "unrecorded", partner: null, source: null, campaign: null, placed: 2, paid: 1, paid_cents: 5_500 },
];

describe("sales by source (D-15.52)", () => {
  it("names channels, adds them up and shows the paid share", () => {
    expect(channelLabel("paid")).toBe("Paid ads");
    expect(channelLabel("unrecorded")).toBe("Not recorded");
    expect(channelLabel("later")).toBe("later");
    expect(paidShare({ placed: 3, paid: 2 })).toBe("67 %");
    expect(paidShare({ placed: 0, paid: 0 })).toBe("–");
    expect(byChannel(ROWS).map((r) => [r.channel, r.placed, r.paid, r.paid_cents])).toEqual([
      ["partner", 5, 3, 16_500],
      ["search", 5, 2, 11_000],
      ["unrecorded", 2, 1, 5_500],
    ]);
  });

  it("reads this month's report and shows each partner's line", async () => {
    const asked: string[] = [];
    const api: Api = {
      get: <T,>(path: string) => {
        asked.push(path);
        return Promise.resolve({ from: "2026-12", to: "2026-12", rows: ROWS } as T);
      },
      post: () => Promise.reject(new Error("no")),
      put: () => Promise.reject(new Error("no")),
    };
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <SalesBySource />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    const partner = (await screen.findByText("AB23CD45")).closest("tr");
    expect(partner).not.toBeNull();
    expect(within(partner as HTMLElement).getByText("$165.00")).toBeInTheDocument();
    expect(within(partner as HTMLElement).getByText("75 %")).toBeInTheDocument();
    expect(screen.getAllByText("Not recorded")).toHaveLength(2);
    expect(asked[0]).toMatch(/^\/staff\/books\/sales-by-source\?from=\d{4}-\d{2}&to=\d{4}-\d{2}$/);
  });
});
