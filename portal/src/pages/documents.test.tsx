import { screen, within } from "@testing-library/react";
import type { Me } from "../api/types";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { AgreementPage, DocumentPage, documentHref, type Documents, DocumentsPage, VerifyPage, verifyUrl } from "./DocumentsPage";

const ME = { cif: "CIF00000001", email: "ada@example.com", full_name: "Ada Trader", date_of_birth: "1990-05-17", residence_country: "DE", status: "active", created_at: 0, accounts: [], orders: [], progressions: [], onboardings: [] } as unknown as Me;

const DOCS: Documents = {
  holder: "Ada Trader",
  sealed: true,
  documents: [
    { kind: "payout", ref: "PO00000001", acc: "ACC00000002", at: Date.UTC(2026, 10, 1), product_id: null, size_cents: null, stage: "funded", amount_cents: 120_000, code: "PO00000001-ABCDEFGHIJKL" },
    { kind: "funded", ref: "ONB00000001", acc: "ACC00000002", at: Date.UTC(2026, 9, 20), product_id: "lite", size_cents: 10_000_000, stage: "funded", amount_cents: null, code: "ONB00000001-MNOPQRSTUVWX" },
    { kind: "agreement", ref: "ONB00000001", acc: "ACC00000002", at: Date.UTC(2026, 9, 19), product_id: "lite", size_cents: 10_000_000, stage: "funded", amount_cents: null, code: null },
    { kind: "pass", ref: "PRG00000001", acc: "ACC00000001", at: Date.UTC(2026, 9, 10), product_id: "lite", size_cents: 10_000_000, stage: "s1", amount_cents: null, code: "PRG00000001-YZ234567ABCD" },
    { kind: "invoice", ref: "ORD00000001", acc: "ACC00000001", at: Date.UTC(2026, 9, 2), product_id: "lite", size_cents: 10_000_000, stage: null, amount_cents: 35_010, code: null },
  ],
};

const routes = (extra: [string, string, number, unknown][] = []) => fakeFetch([["GET", "/me", 200, ME], ["GET", "/me/documents", 200, DOCS], ...extra]);

describe("documents (D-15.26)", () => {
  it("opens each kind where it belongs", () => {
    expect(documentHref({ kind: "invoice", ref: "ORD00000001" })).toBe("/billing/ORD00000001");
    expect(documentHref({ kind: "agreement", ref: "ONB00000001" })).toBe("/documents/agreement/ONB00000001");
    expect(documentHref({ kind: "funded", ref: "ONB00000001" })).toBe("/documents/ONB00000001");
    expect(verifyUrl("PO00000001-ABCDEFGHIJKL", "https://pipridge.com")).toBe("https://pipridge.com/verify/PO00000001-ABCDEFGHIJKL");
  });

  it("lists certificates, agreements and invoices in their groups", async () => {
    renderWith(<DocumentsPage />, fakeAuth(), routes());
    const certificates = await screen.findByRole("region", { name: "Certificates" });
    expect(within(certificates).getAllByRole("link")).toHaveLength(3);
    expect(certificates).toHaveTextContent("Payout certificate$1,200.00 · ACC00000002");
    expect(certificates).toHaveTextContent("Stage 1 passed · Lite $100K");
    expect(within(screen.getByRole("region", { name: "Agreements" })).getByRole("link")).toHaveAttribute("href", "/documents/agreement/ONB00000001");
    expect(within(screen.getByRole("region", { name: "Invoices" })).getByRole("link")).toHaveAttribute("href", "/billing/ORD00000001");
  });

  it("shows a certificate with its holder, facts and check code", async () => {
    renderWith(<DocumentPage refId="ONB00000001" />, fakeAuth(), routes());
    const cert = await screen.findByRole("article");
    expect(cert).toHaveTextContent("Funded trader certificate");
    expect(screen.getByRole("heading", { name: "Ada Trader" })).toBeInTheDocument();
    expect(cert).toHaveTextContent("trades a funded Lite $100K account");
    expect(screen.getByRole("img", { name: /QR code/ })).toHaveAttribute("src", "/api/verify/ONB00000001-MNOPQRSTUVWX/qr.svg");
    expect(screen.getByRole("link", { name: /\/verify\/ONB00000001-MNOPQRSTUVWX$/ })).toBeInTheDocument();
  });

  it("refuses a certificate the trader does not hold", async () => {
    renderWith(<DocumentPage refId="PRG00000009" />, fakeAuth(), routes());
    expect(await screen.findByText("No such certificate.")).toBeInTheDocument();
  });

  it("shows the signed agreement as signed, with its fingerprint", async () => {
    const contract = { contract: "CTR00000001", sha256: "ab".repeat(32), draft: false, body: "1. The trader trades a simulated account.", created_at: 0 };
    renderWith(<AgreementPage onb="ONB00000001" />, fakeAuth(), routes([["GET", "/me/onboardings/ONB00000001/contract", 200, contract]]));
    expect(await screen.findByText("1. The trader trades a simulated account.")).toBeInTheDocument();
    expect(screen.getByText(/Signed by Ada Trader on .* Agreement CTR00000001, onboarding ONB00000001\./)).toBeInTheDocument();
    expect(screen.getByText(new RegExp(`SHA-256\\): ${"ab".repeat(32)}`))).toBeInTheDocument();
  });

  it("checks a certificate publicly, and says when a code is not genuine", async () => {
    const good = { code: "PO00000001-ABCDEFGHIJKL", kind: "payout", holder: "Ada T.", product_id: null, size_cents: null, stage: "funded", amount_cents: 120_000, at: Date.UTC(2026, 10, 1) };
    const anon = fakeAuth({ status: "anonymous", session: null });
    const { unmount } = renderWith(<VerifyPage code="PO00000001-ABCDEFGHIJKL" />, anon, fakeFetch([["GET", "/verify/PO00000001-ABCDEFGHIJKL", 200, good]]));
    expect(await screen.findByText(/Genuine/)).toBeInTheDocument();
    expect(screen.getByText(/has received a payout of/)).toHaveTextContent("Ada T. has received a payout of $1,200.00");
    unmount();
    renderWith(<VerifyPage code="PO00000001-AAAAAAAAAAAA" />, anon, fakeFetch([["GET", "/verify/PO00000001-AAAAAAAAAAAA", 404, { detail: { code: "not_found" } }]]));
    expect(await screen.findByText(/No valid certificate has this code/)).toBeInTheDocument();
  });
});
