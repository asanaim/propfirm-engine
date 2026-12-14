import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { certificateSvg } from "../lib/certificateImage";
import type { Me } from "../api/types";
import { fakeAuth, fakeFetch, renderWith } from "../test-utils";
import { AgreementPage, agreementFile, DocumentPage, documentHref, versionLabel, type Documents, DocumentsPage, VerifyPage, verifyUrl } from "./DocumentsPage";

const ME = { cif: "CIF00000001", email: "ada@example.com", full_name: "Ada Trader", date_of_birth: "1990-05-17", residence_country: "DE", status: "active", created_at: 0, accounts: [], orders: [], progressions: [], onboardings: [] } as unknown as Me;

const DOCS: Documents = {
  holder: "Ada Trader",
  sealed: true,
  documents: [
    { kind: "payout", ref: "PO00000001", acc: "ACC00000002", at: Date.UTC(2026, 10, 1), product_id: null, size_cents: null, stage: "funded", amount_cents: 120_000, code: "PO00000001-ABCDEFGHIJKL" },
    { kind: "funded", ref: "ONB00000001", acc: "ACC00000002", at: Date.UTC(2026, 9, 20), product_id: "lite", size_cents: 10_000_000, stage: "funded", amount_cents: null, code: "ONB00000001-MNOPQRSTUVWX" },
    { kind: "agreement", ref: "ONB00000001", acc: "ACC00000002", at: Date.UTC(2026, 9, 19), product_id: "lite", size_cents: 10_000_000, stage: "funded", amount_cents: null, code: null, version: "funded-agreement-v4" },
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
    const agreements = screen.getByRole("region", { name: "Agreements" });
    expect(within(agreements).getByRole("link")).toHaveAttribute("href", "/documents/agreement/ONB00000001");
    expect(agreements).toHaveTextContent("ACC00000002 · version v4"); // D-15.74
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
    const contract = { contract: "CTR00000001", template: "funded-agreement-v4", sha256: "ab".repeat(32), draft: false, body: "1. The trader trades a simulated account.", created_at: 0 };
    renderWith(<AgreementPage onb="ONB00000001" />, fakeAuth(), routes([["GET", "/me/onboardings/ONB00000001/contract", 200, contract]]));
    expect(await screen.findByText("1. The trader trades a simulated account.")).toBeInTheDocument();
    expect(screen.getByText(/Signed by Ada Trader on .* Agreement CTR00000001, onboarding ONB00000001\./)).toBeInTheDocument();
    expect(screen.getByText(new RegExp(`SHA-256\\): ${"ab".repeat(32)}`))).toBeInTheDocument();
    expect(screen.getByText(/Template funded-agreement-v4\./)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download the text" })).toBeInTheDocument();
  });

  it("makes the download from the text exactly as signed (D-15.74)", () => {
    const file = agreementFile({ contract: "CTR00000001", template: "funded-agreement-v4", sha256: "ab".repeat(32), body: "1. Terms.\n" }, "Ada Trader", "ONB00000001", "19 Oct 2026");
    expect(file.name).toBe("ONB00000001-funded-agreement-v4.txt");
    expect(file.text.startsWith("Funded agreement CTR00000001 (funded-agreement-v4)\nSigned by Ada Trader on 19 Oct 2026, onboarding ONB00000001.\n")).toBe(true);
    expect(file.text.endsWith(`${"-".repeat(72)}\n1. Terms.\n`)).toBe(true);
    expect(agreementFile({ contract: "CTR00000002", sha256: "x", body: "b" }, "A", "ONB00000002", "d").name).toBe("ONB00000002-CTR00000002.txt");
    expect([versionLabel("funded-agreement-v12"), versionLabel("custom")]).toEqual(["v12", "custom"]);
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

describe("certificates (D-15.86)", () => {
  it("shows the certificates to earn, the ones not earned grey", async () => {
    renderWith(<DocumentsPage />, fakeAuth(), routes());
    const earn = await screen.findByRole("region", { name: "Certificates to earn" });
    const items = within(earn).getAllByRole("listitem");
    expect(items.map((li) => li.getAttribute("aria-label"))).toEqual(["Stage 1 passed: earned", "Stage 2 passed: not yet earned", "Funded trader: earned", "First payout: earned"]);
    expect(items[1]).toHaveClass("locked");
    expect(items[0]).toHaveClass("earned");
  });

  it("chooses the name printed on certificates", async () => {
    const fetcher = routes([["PUT", "/me/certificate-name", 200, { holder: "Gold Rush", name: { style: "nickname", nickname: "Gold Rush" } }]]);
    renderWith(<DocumentsPage />, fakeAuth(), fetcher);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("radio", { name: "A nickname" }));
    await user.type(screen.getByRole("textbox", { name: /Nickname/ }), "Gold Rush");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/Now printed: Gold Rush\./)).toBeInTheDocument();
    const put = fetcher.mock.calls.find(([, init]) => init?.method === "PUT");
    expect(JSON.parse(put?.[1]?.body as string)).toEqual({ style: "nickname", nickname: "Gold Rush" });
  });

  it("offers the image and the share link on a certificate", async () => {
    renderWith(<DocumentPage refId="ONB00000001" />, fakeAuth(), routes());
    expect(await screen.findByRole("button", { name: "Download image" })).toBeInTheDocument();
    const user = userEvent.setup(); // installs its own clipboard: replace it after
    const writeText = vi.fn(() => Promise.resolve());
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    Object.defineProperty(navigator, "share", { value: undefined, configurable: true });
    await user.click(screen.getByRole("button", { name: "Share" }));
    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/verify/ONB00000001-MNOPQRSTUVWX`);
    expect(await screen.findByRole("button", { name: "Check link copied" })).toBeInTheDocument();
  });

  it("draws the certificate as SVG with the words escaped", () => {
    const svg = certificateSvg({ brand: "pipridge", kicker: "Funded trader certificate", presented: "This certifies that", holder: "A <b>&", statement: "trades a funded Lite $100K account", facts: [["Date", "1 Nov 2026"]], check: "Check at x · Code y", note: "Simulated.", qrSvg: "<svg/>" });
    expect(svg.startsWith("<svg")).toBe(true);
    expect(svg).toContain("A &lt;b&gt;&amp;");
    expect(svg).toContain("FUNDED TRADER CERTIFICATE");
    expect(svg).toContain('href="data:image/svg+xml;base64,');
    expect(svg).not.toContain("<b>");
  });
});
