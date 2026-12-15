import { describe, expect, it } from "vitest";
import { blockers, line, NEXT, type IncidentRow } from "./Incidents";

const BASE: IncidentRow = {
  ref: "INC00000001",
  class: "price",
  severity: "sev1",
  title: "Gold prices frozen",
  opened_by: "a",
  opened_at: 1,
  started_at: 1,
  status: "resolved",
  commander: "a",
  accounts: [],
  actions: [],
  review: null,
  open_actions: 1,
};

describe("incident records (M30, D-15.102)", () => {
  it("moves forward only", () => {
    expect(NEXT.open).toBe("contained");
    expect(NEXT.resolved).toBe("closed");
    expect(NEXT.closed).toBeNull();
  });
  it("says what stands before closing", () => {
    expect(blockers(BASE)).toEqual(["write the review", "1 corrective action(s) not done"]);
    expect(blockers({ ...BASE, review: { root_cause: "r", impact: "i" }, open_actions: 0 })).toEqual([]);
    expect(blockers({ ...BASE, status: "open", open_actions: 0, review: { root_cause: "r", impact: "i" } })).toEqual(["resolve it first"]);
  });
  it("reads each timeline line in words", () => {
    expect(line("status", { status: "contained", text: "symbol frozen" })).toBe("Status: contained. symbol frozen");
    expect(line("action_done", { no: 1, note: "alert added" })).toBe("Action 1 done: alert added");
    expect(line("account", { account: "ACC00000007" })).toBe("Account affected: ACC00000007");
  });
});
