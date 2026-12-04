import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { sizeText, StatusPill, TONES, toneOf, uploadHint } from "./status";

describe("status pills (rule AC29)", () => {
  it("gives each of the five states one fixed colour and fill", () => {
    expect(toneOf("proposed")).toBe("pending");
    expect(toneOf("Applied")).toBe("approved");
    expect(toneOf("off")).toBe("disabled");
    expect(toneOf("breached")).toBeNull();
    const looks = Object.values(TONES).map((t) => `${t.color}/${t.variant}`);
    expect(new Set(looks).size).toBe(5); // no two states look alike
  });

  it("draws a pill with its tone, and a state of its own plainly", () => {
    render(<><StatusPill status="rejected" /><StatusPill status="won" /></>);
    expect(screen.getByText("rejected").closest("[data-tone]")).toHaveAttribute("data-tone", "rejected");
    expect(screen.getByText("won").closest("[data-tone]")).toBeNull();
  });

  it("names the accepted file types and the size", () => {
    expect(uploadHint(["image/png", "image/jpeg", "application/pdf"], 4 * 1024 * 1024, 3)).toBe("PNG, JPEG or PDF, at most 4 MB each, up to 3 files.");
    expect(uploadHint([".csv"], 1_000_000)).toBe("CSV, at most 977 KB.");
    expect(sizeText(1536 * 1024)).toBe("1.5 MB");
    expect(sizeText(1)).toBe("1 KB");
  });

  it("is the only way a screen colours the five states", () => {
    const dir = join(__dirname);
    const offenders: string[] = [];
    for (const name of readdirSync(dir)) {
      if (!name.endsWith(".tsx") || name.includes(".test.") || name === "status.tsx") continue;
      readFileSync(join(dir, name), "utf8").split("\n").forEach((line, i) => {
        if (/<Chip\b/.test(line) && /"(approved|rejected|proposed|applied|enabled|disabled|Enabled|Disabled|Awaiting approval)"/.test(line)) offenders.push(`${name}:${String(i + 1)}`);
      });
    }
    expect(offenders).toEqual([]);
  });
});
