import { createHmac } from "node:crypto";
import { expect, test, type Page, type Request } from "@playwright/test";
import { WITH_SHOW, screenPaths } from "./screens";

// The browser pass of build plan step 7 (D-15.63): a staff login signs in
// at the sign-in server with a password and an authenticator code, then
// every screen of the Office is opened against the running platform with
// the demo data (README, "Demo data"). A screen fails when the browser
// reports an error, the API answers it with a server error or a refusal,
// or the screen shows the error page. Development logins only: the demo
// seed refuses to run outside the sandbox.

const LOGIN = process.env.E2E_LOGIN ?? "owner-a@example.com";
const PASSWORD = process.env.E2E_PASSWORD ?? "12345";
// the demo authenticator secret, raw bytes as the sign-in server keeps it
// (propfirm.demo.seed.DEMO_TOTP_SECRET); demo logins only
const TOTP_SECRET = Buffer.from(process.env.E2E_TOTP_SECRET ?? "pipridge-demo-totp", "utf8");
const SETTLE_MS = 15_000;
const OFFICE = new URL(process.env.E2E_BASE_URL ?? "http://localhost:5174");

/** RFC 6238 (30 seconds, 6 digits, SHA-1), as an authenticator app does. */
function totp(secret: Buffer, nowMs: number): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(nowMs / 30_000)));
  const digest = createHmac("sha1", secret).update(counter).digest();
  const offset = (digest[digest.length - 1] ?? 0) & 0x0f;
  const code = (digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000;
  return code.toString().padStart(6, "0");
}

interface Problem {
  screen: string;
  what: string;
}

/** Watches one page: what went wrong on the screen open now, and the API
calls still waiting for an answer (a long-lived stream is not counted). */
class Watch {
  screen = "sign-in";
  readonly problems: Problem[] = [];
  private readonly pending = new Set<Request>();

  constructor(page: Page) {
    page.on("pageerror", (e) => {
      this.add(`script error: ${e.message}`);
    });
    page.on("console", (m) => {
      // a refused or failed API call is reported once, from its response
      if (m.type() === "error" && !m.text().startsWith("Failed to load resource")) this.add(`console: ${m.text()}`);
    });
    page.on("request", (r) => {
      if (isApi(r) && r.resourceType() !== "eventsource") this.pending.add(r);
    });
    page.on("requestfinished", (r) => {
      this.pending.delete(r);
    });
    page.on("requestfailed", (r) => {
      this.pending.delete(r);
      // a call the app gave up on when the screen changed is not a fault
      if (isApi(r) && r.failure()?.errorText !== "net::ERR_ABORTED") this.add(`${r.method()} ${apiPath(r)} failed: ${r.failure()?.errorText ?? "?"}`);
    });
    page.on("response", (r) => {
      const req = r.request();
      if (isApi(req) && r.status() >= 400) this.add(`${req.method()} ${apiPath(req)} answered ${r.status()}`);
    });
  }

  add(what: string): void {
    this.problems.push({ screen: this.screen, what });
  }

  /** Waits until the screen's API calls are answered and nothing is still
  loading, at most SETTLE_MS. */
  async settle(page: Page): Promise<void> {
    const until = Date.now() + SETTLE_MS;
    let quietSince = Date.now();
    while (Date.now() < until) {
      const loading = await page.locator('[role="progressbar"]').count();
      if (this.pending.size > 0 || loading > 0) quietSince = Date.now();
      else if (Date.now() - quietSince >= 750) return;
      await page.waitForTimeout(100);
    }
    this.add(`still loading after ${SETTLE_MS / 1000} s`);
  }
}

function isApi(r: Request): boolean {
  return new URL(r.url()).pathname.startsWith("/api/");
}

function apiPath(r: Request): string {
  return new URL(r.url()).pathname;
}

async function signIn(page: Page): Promise<void> {
  await page.goto("/");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.locator("#username").fill(LOGIN);
  await page.locator("#password").fill(PASSWORD);
  await page.locator("#kc-login").click();
  // a code about to expire could reach the server after it has: wait for
  // the next one when less than 5 seconds are left
  const left = 30_000 - (Date.now() % 30_000);
  if (left < 5_000) await page.waitForTimeout(left + 500);
  await page.locator("#otp").fill(totp(TOTP_SECRET, Date.now()));
  await page.locator("#kc-login").click();
  // back at the Office, the sign-in answer redeemed: the top bar's home
  // link shows only when signed in (the URL alone can't tell, since a
  // callback that could not be redeemed also lands on "/")
  try {
    await page.getByRole("link", { name: "pipridge Office home" }).waitFor({ timeout: 30_000 });
  } catch {
    const text = (await page.locator("body").innerText()).replace(/\s+/g, " ").slice(0, 400);
    const at = new URL(page.url());
    const site = at.origin === OFFICE.origin ? "the Office" : "the sign-in server";
    throw new Error(`not signed in; on ${site} at ${at.pathname}: ${text}`);
  }
}

async function open(page: Page, watch: Watch, path: string): Promise<void> {
  watch.screen = path;
  await page.evaluate((hash) => {
    window.location.hash = hash;
  }, `#${path}`);
  await watch.settle(page);
  if (await page.getByText(/something went wrong/i).count()) watch.add("the error page is shown");
  if (await page.getByText(/not a staff login|sign in with your password/i).count()) watch.add("signed out");
}

test("every screen of the Office opens without an error", async ({ page }) => {
  const watch = new Watch(page);
  await signIn(page);
  await expect(page.getByText(/something went wrong/i)).toHaveCount(0);

  const opened: string[] = [];
  for (const path of screenPaths()) {
    await test.step(path, async () => {
      await open(page, watch, path);
      opened.push(path);
      const resource = path.slice(1);
      if (!(WITH_SHOW as readonly string[]).includes(resource)) return;
      // the record screen: the list's first record, when the demo data has one
      const link = page.locator(`a[href^="#/${resource}/"][href$="/show"]`).first();
      const href = (await link.count()) > 0 ? await link.getAttribute("href") : null;
      if (href !== null) {
        await open(page, watch, href.slice(1));
        opened.push(href.slice(1));
      }
    });
  }

  test.info().annotations.push({ type: "screens opened", description: opened.join(" ") });
  const report = watch.problems.map((p) => `${p.screen}: ${p.what}`);
  await test.info().attach("problems.txt", { body: report.join("\n") || "none", contentType: "text/plain" });
  expect(report, `${report.length} problems on ${new Set(watch.problems.map((p) => p.screen)).size} screens`).toEqual([]);
});
