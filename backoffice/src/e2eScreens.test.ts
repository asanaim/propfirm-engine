// @vitest-environment node
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { PAGES, RESOURCES, WITH_SHOW, screenPaths } from "../e2e/screens";

// The browser pass (e2e/screens.spec.ts, D-15.63) opens the screens listed
// in e2e/screens.ts; it runs weekly, not on pull requests, so this check
// (run on every pull request) keeps that list equal to the app's routes.
const app = readFileSync(fileURLToPath(new URL("./App.tsx", import.meta.url)), "utf8");

function matches(pattern: RegExp): string[] {
  return [...app.matchAll(pattern)].map((m) => m[1] ?? "");
}

describe("the browser pass covers every screen", () => {
  it("lists every resource of App.tsx", () => {
    const resources = matches(/<Resource name="([^"]+)"/g);
    expect([...resources].sort()).toEqual([...RESOURCES].sort());
  });

  it("opens the record screen of every resource that has one", () => {
    const shown = matches(/<Resource name="([^"]+)"[^>]*\bshow=\{/g);
    expect([...shown].sort()).toEqual([...WITH_SHOW].sort());
  });

  it("lists every custom route of App.tsx", () => {
    const routes = matches(/<Route path="\/([^"]+)"/g);
    expect([...routes].sort()).toEqual([...PAGES].sort());
  });

  it("opens each screen once, the dashboard first", () => {
    const paths = screenPaths();
    expect(paths[0]).toBe("/");
    expect(new Set(paths).size).toBe(paths.length);
    expect(paths).toHaveLength(1 + RESOURCES.length + PAGES.length);
  });
});
