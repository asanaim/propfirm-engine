import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { FormDialog, ListActions, matches, NoMatch, searchText, useSearch } from "./list";

const ROWS = [
  { id: "CIF00000001", note: "Asked by email" },
  { id: "CIF00000002", note: "Retention ended" },
];

function Harness() {
  const s = useSearch(ROWS, (r) => searchText(r.id, r.note));
  return (
    <>
      <ListActions label="rows" query={s.query} onQuery={s.setQuery} onAdd={() => undefined} />
      <ul>{s.shown.map((r) => <li key={r.id}>{r.id}</li>)}</ul>
      <NoMatch query={s.query} shown={s.shown.length} total={ROWS.length} />
    </>
  );
}

describe("the list screen pattern (rule AC29)", () => {
  it("matches every word, case ignored", () => {
    expect(matches("CIF00000001 Asked by email", "email cif0000000")).toBe(true);
    expect(matches("CIF00000001 Asked by email", "email phone")).toBe(false);
    expect(matches("anything", "  ")).toBe(true);
    expect(searchText("a", null, 3, undefined)).toBe("a 3");
  });

  it("filters the rows and says when nothing matches", async () => {
    render(<Harness />);
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    await userEvent.type(screen.getByLabelText("Search rows"), "retention");
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["CIF00000002"]);
    await userEvent.type(screen.getByLabelText("Search rows"), " nothing");
    expect(screen.getByText(/Nothing matches/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add New" })).toBeInTheDocument();
  });

  it("opens a form in a popup that closes", async () => {
    const close = vi.fn();
    render(<FormDialog open title="New code" onClose={close}><input aria-label="Code" /></FormDialog>);
    expect(screen.getByRole("dialog")).toHaveTextContent("New code");
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(close).toHaveBeenCalled();
  });

  it("is used by every list screen, and creating happens in a popup", () => {
    const read = (name: string) => readFileSync(join(__dirname, name), "utf8");
    const lists = ["Books", "Classes", "Coupons", "Disputes", "Erasures", "Languages", "Liabilities", "Marketing", "Newsletter", "PaymentMethods", "Receipts", "Referrals", "Subscribers", "Tickets", "Transfers"];
    for (const name of lists) expect(read(`${name}.tsx`), name).toContain("<ListActions");
    for (const name of ["Books", "Coupons", "Disputes", "Erasures", "Languages", "Liabilities", "Marketing", "Newsletter", "PaymentMethods"]) expect(read(`${name}.tsx`), name).toContain("<FormDialog");
  });
});
