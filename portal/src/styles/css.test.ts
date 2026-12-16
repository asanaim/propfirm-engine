import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, it } from "vitest";

// A stylesheet with an unclosed block still loads, but every rule after the
// break is lost (this happened once in a merge); keep the blocks balanced.
it("closes every block it opens", () => {
  const css = readFileSync(resolve(__dirname, "portal.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
  let depth = 0;
  for (const ch of css) {
    if (ch === "{") depth++;
    if (ch === "}") depth--;
    expect(depth).toBeGreaterThanOrEqual(0);
  }
  expect(depth).toBe(0);
});

// The header's switcher and bell were bare browser buttons once, unlike the
// account menu beside them; and the left menu stood still while the top bar
// and the Office menus move. Keep both styled.
it("styles the header's switcher and bell and moves the left menu", () => {
  const css = readFileSync(resolve(__dirname, "portal.css"), "utf8");
  expect(css).toMatch(/\.account-switcher \.dropdown-button,\s*\.bell-menu \.dropdown-button \{[^}]*border-radius: 999px/);
  expect(css).toMatch(/\.side-menu li,\s*\.side-group \{[^}]*animation: side-rise/);
  expect(css).toMatch(/\.side-menu a\[aria-current="page"\]::before \{[^}]*animation: side-bar/);
});
