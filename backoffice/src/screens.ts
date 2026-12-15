/** Which screens a login sees, from its permissions (the API enforces
them again on every request; hiding is only for clarity). */
export function screensFor(permissions: readonly string[]): Set<string> {
  const has = (p: string) => permissions.includes(p);
  const out = new Set(["notifications", "apprentice-proposals"]);
  if (has("staff.view") || has("staff.view_masked")) {
    for (const s of ["traders", "transactions", "payouts", "cases", "onboardings", "progressions"]) out.add(s);
  }
  if (has("staff.view")) out.add("tickets"); // support tickets (AC21): never masked, so not apprentices
  if (has("news.desk")) out.add("news");
  if (has("incident.work")) out.add("incidents"); // incident records (M30, D-15.102)
  if (has("staff.directory")) for (const s of ["members", "grants", "cutoffs"]) out.add(s);
  if (has("settings.view")) for (const s of ["proposals", "changes", "anomalies", "audit", "settings"]) out.add(s);
  if (has("settings.change")) out.add("policies"); // owners propose; the API checks the tier
  if (has("settings.change")) out.add("site"); // the website's text (AC07)
  if (has("settings.change")) out.add("methods"); // payment methods (AC13)
  if (has("settings.change")) out.add("templates"); // notification templates (AC12)
  if (has("settings.change")) out.add("offering"); // products and sizes on sale (D4)
  if (has("settings.change")) out.add("system"); // system information (AC23); the API checks admin tier
  return out;
}
