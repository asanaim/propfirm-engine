import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { UserManager } from "oidc-client-ts";
import { AdminContext, testDataProvider } from "react-admin";
import { describe, expect, it } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { type MarketingDesk, type MarketingMessage, MarketingPage, reach } from "./Marketing";

const BASE: MarketingMessage = {
  id: 1,
  title: "New Lite size",
  body: "A $25,000 Lite account is in the shop.",
  link: "/shop",
  created_by: "admin-1",
  created_at: 0,
  state: "approved",
  decided_by: "admin-2",
  decided_at: 1,
  reason: null,
  pushed: 12,
  emailed: 0,
};

describe("marketing messages (D-15.54)", () => {
  it("says where an approved message went", () => {
    expect(reach(BASE, false)).toBe("shown in the portal, pushed to 12 traders");
    expect(reach({ ...BASE, pushed: 1, emailed: 4 }, true)).toBe("shown in the portal, pushed to 1 trader, emailed to 4");
    expect(reach({ ...BASE, state: "proposed" }, false)).toBe("");
  });

  it("proposes a message and offers decisions on a proposal", async () => {
    const posted: [string, unknown][] = [];
    const desk: MarketingDesk = {
      on: true,
      email: false,
      links: ["/", "/shop"],
      messages: [{ ...BASE, id: 2, state: "proposed", decided_by: null, decided_at: null }],
    };
    const api: Api = {
      get: <T,>() => Promise.resolve(desk as T),
      post: <T,>(path: string, body: unknown) => {
        posted.push([path, body]);
        return Promise.resolve({} as T);
      },
      put: () => Promise.reject(new Error("no")),
    };
    render(
      <AdminContext dataProvider={testDataProvider()}>
        <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>
          <MarketingPage />
        </BackOfficeContext.Provider>
      </AdminContext>,
    );
    expect(await screen.findByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(screen.getByText(/Marketing email is off/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "New message" }));
    fireEvent.change(await screen.findByLabelText("Title"), { target: { value: "Winter offers" } });
    fireEvent.change(screen.getByLabelText("Text"), { target: { value: "Winter offers start Monday." } });
    fireEvent.click(screen.getByRole("button", { name: "Propose" }));
    const proposal: Record<string, string> = { title: "Winter offers", body: "Winter offers start Monday.", link: "/" };
    await waitFor(() => {
      expect(posted[0]).toEqual(["/staff/marketing", proposal]);
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => {
      expect(posted[1]).toEqual(["/staff/marketing/2/decision", { decision: "approve" }]);
    });
  });
});
