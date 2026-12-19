import { render, screen } from "@testing-library/react";
import { AdminContext, RecordContextProvider, testDataProvider } from "react-admin";
import { describe, expect, it } from "vitest";
import { linkFor } from "./Home";
import { ContractTermsWarning } from "./resources/reviews";
import { areaOf } from "./work";

/** Funded contracts without a firm name and governing law (gap G2,
D-15.152): the onboarding says why it waits, and an admin's work list
carries the item to set both. */

function show(record: Record<string, unknown>) {
  render(
    <AdminContext dataProvider={testDataProvider()}>
      <RecordContextProvider value={{ id: "ONB00000001", ...record }}>
        <ContractTermsWarning />
      </RecordContextProvider>
    </AdminContext>,
  );
}

describe("contract terms", () => {
  it("warns on an onboarding that waits for the contract's terms", () => {
    show({ status: "contract", waiting_for: "contract_terms" });
    expect(screen.getByRole("alert")).toHaveTextContent("firm name and governing law are not set");
  });

  it("says nothing on an onboarding that does not wait for them", () => {
    show({ status: "contract", waiting_for: null });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("files the work item under Settings and opens the waiting onboardings", () => {
    expect(areaOf("contract_terms")).toBe("Settings");
    expect(linkFor({ kind: "contract_terms", ref: "contract" })).toBe(`/onboardings?filter=${encodeURIComponent('{"status":"contract"}')}`);
  });
});
