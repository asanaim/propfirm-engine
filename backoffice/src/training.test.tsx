import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { UserManager } from "oidc-client-ts";
import type { ReactNode } from "react";
import { AdminContext, RecordContextProvider, testDataProvider } from "react-admin";
import { describe, expect, it, vi } from "vitest";
import { StepUpRequired, type Api } from "./api";
import { BackOfficeContext } from "./context";
import { Training, trainingStatus, type TrainingRow } from "./resources/staff";
import { GraduateButton, graduateBody } from "./resources/staffForms";

/** The training gate's screen and graduation (gap G1, D-15.151): staff
record a course pass per section, and an admin graduates a recommended
apprentice, so section levels and graduations can be approved. */

function mount(ui: ReactNode, post: (path: string, body: unknown) => Promise<unknown>) {
  const api: Api = {
    get: <T,>() => Promise.resolve({} as T),
    post: <T,>(path: string, body?: unknown) => post(path, body) as Promise<T>,
    put: () => Promise.reject(new Error("no")),
  };
  render(
    <AdminContext dataProvider={testDataProvider()}>
      <BackOfficeContext.Provider value={{ api, manager: {} as UserManager }}>{ui}</BackOfficeContext.Provider>
    </AdminContext>,
  );
}

function type(label: string, value: string) {
  fireEvent.change(within(screen.getByRole("dialog")).getByLabelText(label), { target: { value } });
}

const row = (over: Partial<TrainingRow>): TrainingRow => ({
  section: "kyc",
  course: "kyc-aml",
  title: "KYC and AML",
  version: 1,
  held: false,
  requested: false,
  status: "missing",
  passed_at: null,
  valid_until: null,
  assessor: null,
  ...over,
});

describe("training status", () => {
  it("says when a missing course blocks the level asked for", () => {
    expect(trainingStatus(row({ requested: true }), true)).toBe("not passed: the level asked for cannot be approved yet");
    expect(trainingStatus(row({ held: true }), true)).toBe("not passed");
    expect(trainingStatus(row({ requested: true }), false)).toBe("not passed (the gate is off)");
    expect(trainingStatus(row({ status: "expiring", valid_until: 0 }), true)).toMatch(/: refresh soon$/);
    expect(trainingStatus(row({ status: "valid", valid_until: 0 }), true)).toMatch(/^valid until /);
  });
});

describe("training table", () => {
  it("lists held and asked-for sections first and records a pass with what was assessed", async () => {
    const post = vi.fn(() => Promise.resolve({}));
    const record = {
      id: "STF00000007",
      sid: "STF00000007",
      status: "active",
      training_gate: true,
      training: [
        row({ section: "support", course: "support-basics", title: "Trader support" }),
        row({ section: "payouts", course: "payouts-finance", title: "Payouts", requested: true }),
        row({ section: "kyc", held: true, status: "valid", passed_at: 0, valid_until: 1, assessor: "kc-lead" }),
      ],
    };
    mount(
      <RecordContextProvider value={record}>
        <Training />
      </RecordContextProvider>,
      post,
    );
    const table = screen.getByRole("table", { name: "training" });
    const sections = within(table).getAllByRole("row").slice(1).map((r) => within(r).getAllByRole("cell")[0]?.textContent);
    expect(sections).toEqual(["payouts", "kyc", "support"]);
    expect(within(table).getByText("not passed: the level asked for cannot be approved yet")).toBeInTheDocument();
    expect(within(table).getByText(/by kc-lead$/)).toBeInTheDocument();
    const payouts = within(table).getAllByRole("row")[1];
    if (payouts === undefined) throw new Error("no payouts row");
    fireEvent.click(within(payouts).getByRole("button", { name: "Record a pass" }));
    type("What was assessed (e.g. course and test passed, 86 %)", "course and test passed, 91 %");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Record a pass" }));
    await waitFor(() => {
      expect(post).toHaveBeenCalledWith("/staff/members/STF00000007/training", { section: "payouts", note: "course and test passed, 91 %" });
    });
  });

  it("offers no pass for a member who has left", () => {
    const record = { id: "STF00000008", sid: "STF00000008", status: "left", training_gate: true, training: [row({})] };
    mount(
      <RecordContextProvider value={record}>
        <Training />
      </RecordContextProvider>,
      vi.fn(() => Promise.resolve({})),
    );
    expect(screen.queryByRole("button", { name: "Record a pass" })).toBeNull();
  });
});

describe("graduation", () => {
  it("needs a new login (never the apprentice's) and a reason", () => {
    expect(graduateBody(" kc-new ", " bea@firm.test ", " passed ", "kc-app")).toEqual({ subject: "kc-new", email: "bea@firm.test", reason: "passed" });
    expect(graduateBody("kc-new", "", "passed", null)).toEqual({ subject: "kc-new", reason: "passed" });
    expect(graduateBody("kc-app", "", "passed", "kc-app")).toBeNull();
    expect(graduateBody("kc new", "", "passed", null)).toBeNull();
    expect(graduateBody("kc-new", "", " ", null)).toBeNull();
  });

  it("graduates on the new login, offering the second factor when the API asks", async () => {
    let calls = 0;
    const post = vi.fn(() => {
      calls += 1;
      return calls === 1 ? Promise.reject(new StepUpRequired("mfa_stale", "step up")) : Promise.resolve({});
    });
    mount(<GraduateButton sid="APP00000003" apprenticeLogin="kc-app" />, post);
    fireEvent.click(screen.getByRole("button", { name: "Graduate" }));
    const send = within(screen.getByRole("dialog")).getByRole("button", { name: "Graduate" });
    expect(send).toBeDisabled();
    type("New Keycloak user id", "kc-app-staff");
    type("Reason (kept with the record)", "recommended by the mentor, course passed");
    fireEvent.click(send);
    await waitFor(() => {
      expect(within(screen.getByRole("dialog")).getByRole("button", { name: "Confirm it is you" })).toBeInTheDocument();
    });
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Graduate" }));
    await waitFor(() => {
      expect(post).toHaveBeenLastCalledWith("/staff/members/APP00000003/graduate", { subject: "kc-app-staff", reason: "recommended by the mentor, course passed" });
    });
    expect(post).toHaveBeenCalledTimes(2);
  });
});
