import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { UserManager } from "oidc-client-ts";
import type { ReactNode } from "react";
import { AdminContext, testDataProvider } from "react-admin";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { NewsWindows, type NewsWindow } from "./Reports";

/** Cancelling a news window from the Office (gap G10, D-15.157): every
window in the engine not over yet, and an admin's Cancel on one that has
not started, sent with a reason. */

function mount(ui: ReactNode, post: (path: string, body: unknown) => void) {
  const api: Api = {
    get: <T,>() => Promise.resolve({} as T),
    post: <T,>(path: string, body?: unknown) => {
      post(path, body);
      return Promise.resolve({} as T);
    },
    put: () => Promise.reject(new Error("no")),
  };
  render(
    <AdminContext dataProvider={testDataProvider()}>
      <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>{ui}</BackOfficeContext.Provider>
    </AdminContext>,
  );
}

const windows: NewsWindow[] = [
  { event_id: "2027-01-08-us-employment", title: "US jobs", start_ts: 1, end_ts: 2, symbols: ["EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD", "US30", "NAS100"], started: true },
  { event_id: "2027-01-13-us-cpi", title: null, start_ts: 3, end_ts: 4, symbols: ["EUR/USD"], started: false },
];

describe("news windows", () => {
  it("cancels a window that has not started, with a reason", async () => {
    const post = vi.fn();
    mount(<NewsWindows windows={windows} canCancel onDone={vi.fn()} />, post);
    const table = screen.getByRole("table", { name: "windows in the engine" });
    expect(within(table).getByText("open now")).toBeInTheDocument();
    expect(within(table).getByText("EUR/USD, GBP/USD, USD/JPY, XAU/USD and 2 more")).toBeInTheDocument();
    expect(within(table).getByText("2027-01-13-us-cpi")).toBeInTheDocument(); // no title: the id
    const buttons = within(table).getAllByRole("button", { name: "Cancel window" });
    expect(buttons).toHaveLength(1); // the started one cannot be cancelled
    fireEvent.click(buttons[0] as HTMLElement);
    fireEvent.change(within(screen.getByRole("dialog")).getByLabelText("Why (the release moved or was withdrawn; kept with the record)"), {
      target: { value: "BLS moved it to Jan 14" },
    });
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel window" }));
    await waitFor(() => {
      expect(post).toHaveBeenCalledWith("/admin/news/events/2027-01-13-us-cpi/cancel", { reason: "BLS moved it to Jan 14" });
    });
  });

  it("offers no Cancel without news.cancel", () => {
    mount(<NewsWindows windows={windows} canCancel={false} onDone={vi.fn()} />, vi.fn());
    expect(screen.queryByRole("button", { name: "Cancel window" })).toBeNull();
  });
});
