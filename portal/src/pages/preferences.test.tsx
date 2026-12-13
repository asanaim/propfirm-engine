import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { formatDate } from "../lib/money";
import { chosenZone, displayZone, setDisplayZone } from "../lib/zone";
import { noticeRows, type Preferences, PreferencesCard } from "./Preferences";

const PREFS: Preferences = {
  time_zone: null,
  notices: [
    { kind: "stage_passed", channel: "email", on: true, fixed: false },
    { kind: "stage_passed", channel: "push", on: true, fixed: false },
    { kind: "purchase_paid", channel: "email", on: true, fixed: true },
    { kind: "purchase_paid", channel: "push", on: true, fixed: false },
    { kind: "loss_warning", channel: "push", on: true, fixed: false },
  ],
};

describe("preferences (D-15.75)", () => {
  afterEach(() => {
    setDisplayZone(null);
  });

  it("groups each kind's channels into one row", () => {
    const rows = noticeRows(PREFS.notices);
    expect(rows.map((r) => r.kind)).toEqual(["stage_passed", "purchase_paid", "loss_warning"]);
    expect(rows[2]?.email).toBeUndefined();
  });

  it("shows dates in the zone chosen, and keeps a bad zone out", () => {
    const at = Date.UTC(2026, 11, 13, 23, 30); // 23:30 UTC: already the 14th in Dhaka
    expect(setDisplayZone("Asia/Dhaka")).toBe(true);
    expect(displayZone()).toBe("Asia/Dhaka");
    expect(formatDate(at)).toMatch(/14/);
    expect(setDisplayZone("America/Los_Angeles")).toBe(true);
    expect(formatDate(at)).toMatch(/13/);
    expect(setDisplayZone("Mars/Base")).toBe(false);
    expect(chosenZone()).toBe("America/Los_Angeles");
    expect(localStorage.getItem("pipridge.zone")).toBe("America/Los_Angeles");
    setDisplayZone(null);
    expect(localStorage.getItem("pipridge.zone")).toBeNull();
  });

  it("saves a zone and a notice choice; a fixed one cannot be changed", async () => {
    const user = userEvent.setup();
    const turnedOff = { ...PREFS, notices: PREFS.notices.map((n) => (n.kind === "stage_passed" && n.channel === "email" ? { ...n, on: false } : n)) };
    const fetcher = fakeFetch([
      ["GET", "/me/preferences", 200, PREFS],
      ["PUT", "/me/preferences/time-zone", 200, { time_zone: "Asia/Dhaka" }],
      ["PUT", "/me/preferences/notices", 200, turnedOff],
    ]);
    renderWith(<PreferencesCard />, fakeAuth(), fetcher);
    const fixed = await screen.findByRole("checkbox", { name: "Purchase paid by email" });
    expect(fixed).toBeDisabled();
    expect(fixed).toBeChecked();
    const row = screen.getByRole("row", { name: /Loss limit warning/ });
    expect(within(row).getByText("not sent")).toBeInTheDocument();

    await user.click(screen.getByRole("checkbox", { name: "Stage passed by email" }));
    expect(await screen.findByRole("checkbox", { name: "Stage passed by email" })).not.toBeChecked();
    const sent = fetcher.mock.calls.find(([u, i]) => u === "/api/me/preferences/notices" && i?.method === "PUT")?.[1]?.body;
    const body = JSON.parse(typeof sent === "string" ? sent : "null") as unknown;
    expect(body).toEqual({ kind: "stage_passed", channel: "email", on: false });

    await user.selectOptions(screen.getByRole("combobox", { name: "Time zone" }), "Asia/Dhaka");
    expect(await screen.findByRole("combobox", { name: "Time zone" })).toHaveValue("Asia/Dhaka");
    expect(chosenZone()).toBe("Asia/Dhaka");
  });
});
