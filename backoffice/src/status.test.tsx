import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { sizeText, StatusPill, TONES, toneOf, uploadHint } from "./status";

/** Every .ts and .tsx file under `dir`, tests left out. */
function sourceFiles(dir: string): string[] {
  const found: string[] = [];
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) found.push(...sourceFiles(path));
    else if (/\.tsx?$/.test(name) && !name.includes(".test.")) found.push(path);
  }
  return found;
}

/** Each `<Chip ...>` element whole: the opening tag read to its end with
braces counted, so a prop that holds an element or a `>` does not end it,
and its children up to `</Chip>` when it is not self closing. */
function chipElements(text: string): string[] {
  const found: string[] = [];
  const start = /<Chip\b/g;
  let m: RegExpExecArray | null;
  while ((m = start.exec(text)) !== null) {
    let depth = 0;
    let end = -1;
    let closed = false;
    for (let i = m.index + 5; i < text.length; i += 1) {
      const c = text[i];
      if (c === "{") depth += 1;
      else if (c === "}") depth -= 1;
      else if (depth === 0 && c === "/" && text[i + 1] === ">") {
        end = i + 2;
        closed = true;
        break;
      } else if (depth === 0 && c === ">") {
        end = i + 1;
        break;
      }
    }
    if (end === -1) break;
    if (!closed) {
      const close = text.indexOf("</Chip>", end);
      if (close !== -1) end = close + "</Chip>".length;
    }
    found.push(text.slice(m.index, end));
    start.lastIndex = end;
  }
  return found;
}

/** Whether a Chip names one of the five states AC29 colours. */
function colouredState(chip: string): boolean {
  return /"(approved|rejected|proposed|applied|enabled|disabled|Enabled|Disabled|Awaiting approval)"/.test(chip);
}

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

  it("finds a Chip element whole, however it is wrapped (L33)", () => {
    const wrapped = 'x\n<Chip\n  size="small"\n  icon={<Done />}\n  label="approved"\n/>\ny';
    expect(chipElements(wrapped)).toEqual(['<Chip\n  size="small"\n  icon={<Done />}\n  label="approved"\n/>']);
    expect(colouredState(chipElements(wrapped)[0] ?? "")).toBe(true);
    expect(chipElements('<Chip label={a > b ? "x" : "y"}>\n  "Awaiting approval"\n</Chip>')).toEqual(['<Chip label={a > b ? "x" : "y"}>\n  "Awaiting approval"\n</Chip>']);
    expect(colouredState('<Chip label="answering" />')).toBe(false);
  });

  it("is the only way a screen colours the five states, in every file of the Office", () => {
    const offenders: string[] = [];
    for (const path of sourceFiles(__dirname)) {
      if (path.endsWith(`${sep}status.tsx`)) continue;
      const text = readFileSync(path, "utf8");
      for (const chip of chipElements(text)) {
        if (colouredState(chip)) offenders.push(`${relative(__dirname, path)}: ${chip.slice(0, 80)}`);
      }
    }
    expect(offenders).toEqual([]);
  });
});
