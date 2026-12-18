import { afterEach, describe, expect, it, vi } from "vitest";
import { downloadBlob } from "./download";

describe("one download helper for the Office (L32)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("clicks a link that is in the page, takes it out, and lets the file go later", () => {
    URL.createObjectURL = () => "blob:x";
    const revoke = vi.fn();
    URL.revokeObjectURL = revoke;
    let inPage = false;
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      inPage = document.body.contains(this);
      expect(this.download).toBe("report.csv");
    });
    let release: (() => void) | null = null;
    downloadBlob(new Blob(["a,b"]), "report.csv", (r) => {
      release = r;
    });
    expect(click).toHaveBeenCalledTimes(1);
    expect(inPage).toBe(true);
    expect(document.querySelector("a[download]")).toBeNull();
    expect(revoke).not.toHaveBeenCalled();
    (release as unknown as () => void)();
    expect(revoke).toHaveBeenCalledWith("blob:x");
  });
});
