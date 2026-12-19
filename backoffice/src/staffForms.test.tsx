import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { UserManager } from "oidc-client-ts";
import type { ReactNode } from "react";
import { AdminContext, testDataProvider } from "react-admin";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "./api";
import { BackOfficeContext } from "./context";
import { AddStaffButton, ChangeLevelButton, dayEnd, joinerBody, joinerMissing, levelBody, MoveButton, moveBody, NO_JOINER } from "./resources/staffForms";

/** The staff directory's forms (D-15.149): add staff, change a level or
tier, move to another team or lead, each sent as the API's own request. */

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

function pick(label: string, option: string) {
  fireEvent.mouseDown(within(screen.getByRole("dialog")).getByRole("combobox", { name: label }));
  fireEvent.click(screen.getByRole("option", { name: option }));
}

function type(label: string, value: string) {
  fireEvent.change(within(screen.getByRole("dialog")).getByLabelText(label), { target: { value } });
}

describe("staff form bodies", () => {
  it("reads a typed day as its last millisecond, refusing what is not a day", () => {
    expect(dayEnd("2027-03-31")).toBe(new Date(2027, 2, 31, 23, 59, 59, 999).getTime());
    expect(["", "2027-02-30", "31/03/2027", "2027-3-1"].map(dayEnd)).toEqual([null, null, null, null]);
  });

  it("builds a joiner, leaving out what is not set", () => {
    const staff = { ...NO_JOINER, subject: " kc-42 ", name: " Bea Okafor ", section: "kyc" as const, level: 2, reason: " hired " };
    expect(joinerBody(staff)).toEqual({ subject: "kc-42", name: "Bea Okafor", kind: "staff", team: "kyc", sections: { kyc: 2 }, reason: "hired" });
    expect(joinerMissing(staff)).toEqual([]);
    // an apprentice is T0 in the section learnt in, with a mentor and a last day
    const apprentice = { ...staff, kind: "apprentice" as const, mentor: "stf00000002", ends: "2027-05-31", tier: 3 };
    const body = joinerBody(apprentice);
    expect(body.sections).toEqual({ kyc: 0 });
    expect(body.mentor).toBe("STF00000002");
    expect(body.ends_at).toBe(dayEnd("2027-05-31"));
    expect(body.tier).toBeUndefined(); // a firm-wide tier is for staff only
    expect(joinerMissing({ ...NO_JOINER, kind: "contractor" })).toEqual(["login id", "name", "sponsor (lead)", "end date", "reason"]);
  });

  it("asks for a level in one section or a firm-wide tier, up or down", () => {
    expect(levelBody("STF00000003", "level", "payouts", 1, " demoted after review ")).toEqual({ sid: "STF00000003", grant: "level", value: "payouts:1", reason: "demoted after review" });
    expect(levelBody("STF00000003", "tier", "", 4, "promoted")).toEqual({ sid: "STF00000003", grant: "tier", value: 4, reason: "promoted" });
    expect(levelBody("STF00000003", "level", "", 2, "x")).toBeNull(); // no section
    expect(levelBody("STF00000003", "tier", "", 3, " ")).toBeNull(); // no reason
  });

  it("moves only when the team or the lead changes, keeping the other", () => {
    const now = { team: "kyc", lead: "STF00000001" };
    expect(moveBody("risk", "", "new desk", now)).toEqual({ team: "risk", lead: "STF00000001", reason: "new desk" });
    expect(moveBody("", "stf00000009", "new lead", now)).toEqual({ team: "kyc", lead: "STF00000009", reason: "new lead" });
    expect(moveBody("kyc", "", "same", now)).toBeNull();
    expect(moveBody("risk", "bob", "bad lead", now)).toBeNull();
  });
});

describe("staff forms", () => {
  it("adds a member of staff once everything needed is there", async () => {
    const post = vi.fn();
    mount(<AddStaffButton />, post);
    fireEvent.click(screen.getByRole("button", { name: "Add staff" }));
    const send = within(screen.getByRole("dialog")).getByRole("button", { name: "Add staff" });
    expect(send).toBeDisabled();
    expect(screen.getByText(/Still needed: login id, name, reason/)).toBeInTheDocument();
    type("Keycloak user id", "kc-42");
    type("Full name", "Bea Okafor");
    pick("Section", "kyc");
    pick("Level in that section", "T2 Specialist");
    type("Reason (kept with the record)", "hired for the KYC desk");
    expect(send).toBeEnabled();
    fireEvent.click(send);
    await waitFor(() => {
      expect(post).toHaveBeenCalledWith("/staff/members", { subject: "kc-42", name: "Bea Okafor", kind: "staff", team: "kyc", sections: { kyc: 2 }, reason: "hired for the KYC desk" });
    });
  });

  it("asks for a lower level, which waits for someone else's approval", async () => {
    const post = vi.fn();
    mount(<ChangeLevelButton sid="STF00000003" kind="staff" />, post);
    fireEvent.click(screen.getByRole("button", { name: "Change level" }));
    expect(screen.getByText(/once someone else approves it/)).toBeInTheDocument();
    pick("Section", "payouts");
    pick("New level", "T1 Associate");
    type("Reason (kept with the record)", "back to associate");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Change level" }));
    await waitFor(() => {
      expect(post).toHaveBeenCalledWith("/staff/grants", { sid: "STF00000003", grant: "level", value: "payouts:1", reason: "back to associate" });
    });
  });

  it("offers a contractor no tier above T2", () => {
    mount(<ChangeLevelButton sid="STF00000004" kind="contractor" />, vi.fn());
    fireEvent.click(screen.getByRole("button", { name: "Change level" }));
    pick("What changes", "The firm-wide tier");
    fireEvent.mouseDown(within(screen.getByRole("dialog")).getByRole("combobox", { name: "New tier" }));
    expect(screen.getAllByRole("option").map((o) => o.textContent)).toEqual(["T1 Associate", "T2 Specialist"]);
  });

  it("moves a member to another section", async () => {
    const post = vi.fn();
    mount(<MoveButton sid="STF00000003" team="kyc" lead={null} />, post);
    fireEvent.click(screen.getByRole("button", { name: "Move" }));
    pick("New team (a section)", "risk");
    type("Reason (kept with the record)", "risk desk needs cover");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Move" }));
    await waitFor(() => {
      expect(post).toHaveBeenCalledWith("/staff/members/STF00000003/move", { team: "risk", lead: null, reason: "risk desk needs cover" });
    });
  });
});
