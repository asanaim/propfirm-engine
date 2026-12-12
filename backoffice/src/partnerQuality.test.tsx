import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { UserManager } from "oidc-client-ts";
import { AdminContext, testDataProvider } from "react-admin";
import { describe, expect, it } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { PartnerQuality, type QualityRow, ratioText, type StopView, switchAction } from "./PartnerQuality";

const RUNNING: StopView = { stopped: false, since: null, stopped_by: null, reason: null, asked_by: null, ask_reason: null };

const ROW: QualityRow = {
  cif: "CIF00000007",
  name: "Ada Partner",
  code: "AB23CD45",
  referred: 3,
  buyers: 2,
  orders: 2,
  sales_cents: 20_000,
  refunds: 1,
  refunded_cents: 5_000,
  chargebacks: 1,
  chargeback_cents: 5_000,
  chargebacks_lost: 1,
  lost_cents: 5_000,
  detector_hits: 4,
  payouts: 1,
  payouts_cents: 12_500,
  net_sales_cents: 10_000,
  payout_ratio_bp: 12_500,
  earned_cents: 2_000,
  taken_back_cents: 1_000,
  cohort_alarm: true,
  stop: RUNNING,
};

describe("partner quality (D-15.62)", () => {
  it("shows the ratio and the next switch step", () => {
    expect(ratioText(12_500)).toBe("125.00 %");
    expect(ratioText(7)).toBe("0.07 %");
    expect(ratioText(null)).toBe("–");
    expect(switchAction(RUNNING)).toEqual({ label: "Stop commission", path: "stop" });
    const stopped = { ...RUNNING, stopped: true, since: 1, stopped_by: "admin-1", reason: "abuse" };
    expect(switchAction(stopped)).toEqual({ label: "Ask to resume", path: "resume" });
    expect(switchAction({ ...stopped, asked_by: "admin-2", ask_reason: "cleared" })).toEqual({ label: "Confirm resume", path: "resume" });
  });

  it("lists partners and stops one with a reason", async () => {
    const posted: [string, unknown][] = [];
    let rows: QualityRow[] = [ROW];
    const api: Api = {
      get: <T,>() => Promise.resolve({ rows } as T),
      post: <T,>(path: string, body?: unknown) => {
        posted.push([path, body]);
        const stop = { ...RUNNING, stopped: true, since: 1, stopped_by: "admin-1", reason: "too many refunds" };
        rows = [{ ...ROW, stop }];
        return Promise.resolve({ cif: ROW.cif, ...stop } as T);
      },
      put: () => Promise.reject(new Error("no")),
    };
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <PartnerQuality />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    const line = (await screen.findByText("Ada Partner")).closest("tr") as HTMLElement;
    expect(within(line).getByText("125.00 %")).toBeInTheDocument();
    expect(within(line).getByText("Cohort alarm")).toBeInTheDocument();
    const button = within(line).getByRole("button", { name: "Stop commission" });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Reason to stop or resume"), { target: { value: "too many refunds" } });
    fireEvent.click(button);
    expect(await screen.findByText("Commission of CIF00000007 stopped.")).toBeInTheDocument();
    expect(posted).toEqual([["/staff/partners/CIF00000007/stop", { reason: "too many refunds" }]]);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Ask to resume" })).toBeInTheDocument();
    });
  });
});
