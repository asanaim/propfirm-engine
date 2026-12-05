import { describe, expect, it } from "vitest";
import { applyBrand, BUILT_IN, type Brand } from "./brand";

const ACME: Brand = {
  ...BUILT_IN,
  name: "Acme Funded",
  font: "manrope",
  font_family: "Manrope Variable",
  tokens: { ink: "#1b2a4a", "ink-hover": "#34405c", "ink-deep": "#0c1321", pip: "#e0a020", "pip-hover": "#e6b34d", paper: "#fbfaf7" },
};

describe("brand tokens (rule AC30)", () => {
  it("sets the tokens and the font of a brand of its own", () => {
    const root = document.createElement("div");
    applyBrand(ACME, root);
    expect(root.style.getPropertyValue("--brand-ink")).toBe("#1b2a4a");
    expect(root.style.getPropertyValue("--brand-ink-deep")).toBe("#0c1321");
    expect(root.style.getPropertyValue("--brand-font")).toBe('"Manrope Variable"');
  });

  it("clears them for the built-in look", () => {
    const root = document.createElement("div");
    applyBrand(ACME, root);
    applyBrand(BUILT_IN, root);
    expect(root.style.getPropertyValue("--brand-ink")).toBe("");
    expect(root.style.getPropertyValue("--brand-font")).toBe("");
  });

  it("lets nothing but a colour or a plain font name reach the style sheet", () => {
    const root = document.createElement("div");
    applyBrand({ ...ACME, font_family: "x; } body { display: none", tokens: { ...ACME.tokens, ink: "red; background: url(x)" } }, root);
    expect(root.style.getPropertyValue("--brand-ink")).toBe("");
    expect(root.style.getPropertyValue("--brand-font")).toBe("");
    expect(root.style.getPropertyValue("--brand-pip")).toBe("#e0a020");
  });
});
