/** Every screen of the Office, as the browser pass opens it (build plan
step 7, D-15.63). `src/e2eScreens.test.ts` holds this list to the routes in
`src/App.tsx`, so a new screen cannot be left out of the pass. */

/** The list screens of react-admin resources (`<Resource name=...>`). */
export const RESOURCES = [
  "payouts",
  "cases",
  "onboardings",
  "progressions",
  "apprentice-proposals",
  "notifications",
  "members",
  "grants",
  "cutoffs",
  "proposals",
  "changes",
] as const;

/** Resources with a record screen: the pass opens the first record of the
list when the demo data has one. */
export const WITH_SHOW = ["payouts", "cases", "onboardings", "progressions", "members"] as const;

/** The custom screens (`<Route path=...>`). */
export const PAGES = [
  "traders",
  "tickets",
  "accounts",
  "offering",
  "transactions",
  "system",
  "anomalies",
  "audit",
  "news",
  "price-feeds",
  "corrections",
  "clusters",
  "classes",
  "cohorts",
  "scaling",
  "coupons",
  "referrals",
  "books",
  "reconciliation",
  "disputes",
  "receipts",
  "transfers",
  "liabilities",
  "exposure",
  "subscribers",
  "newsletter",
  "marketing",
  "extensions",
  "erasures",
  "incidents",
  "profile",
  "policies",
  "site",
  "settings",
  "security",
  "general",
  "brand",
  "languages",
  "notices",
  "payment-methods",
] as const;

/** Hash routes, the dashboard (My work) first. */
export function screenPaths(): string[] {
  return ["/", ...RESOURCES.map((r) => `/${r}`), ...PAGES.map((p) => `/${p}`)];
}
