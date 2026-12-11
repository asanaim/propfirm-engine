import { Chip } from "@mui/material";

/** The five record states every list shows the same way (rule AC29):
fixed colour and fill, so a state reads alike on every screen. */
export type Tone = "enabled" | "pending" | "approved" | "rejected" | "disabled";

export const TONES: Record<Tone, { color: "success" | "warning" | "error" | "default"; variant: "filled" | "outlined"; text: string }> = {
  enabled: { color: "success", variant: "outlined", text: "Enabled" },
  pending: { color: "warning", variant: "filled", text: "Pending approval" },
  approved: { color: "success", variant: "filled", text: "Approved" },
  rejected: { color: "error", variant: "outlined", text: "Rejected" },
  disabled: { color: "default", variant: "outlined", text: "Disabled" },
};

/** The words the back end uses for each of the five, per screen. */
const WORDS: Record<string, Tone> = {
  enabled: "enabled",
  on: "enabled",
  valid: "enabled",
  pending: "pending",
  proposed: "pending",
  recorded: "pending",
  awaiting: "pending",
  approved: "approved",
  applied: "approved",
  confirmed: "approved",
  done: "approved",
  accrued: "approved",
  rejected: "rejected",
  declined: "rejected",
  denied: "rejected",
  disabled: "disabled",
  off: "disabled",
  cancelled: "disabled",
  ended: "disabled",
};

/** The tone of a status word; null: a state of its own (a breach, a case),
shown with its own colour. */
export function toneOf(status: string): Tone | null {
  return WORDS[status.toLowerCase()] ?? null;
}

/** A status pill. `status` is the back end's word; `label` replaces the text
shown (the colour still comes from the status). */
export function StatusPill({ status, label, size = "small" }: { status: string; label?: string; size?: "small" | "medium" }) {
  const tone = toneOf(status);
  if (tone === null) return <Chip size={size} variant="outlined" label={label ?? status} />;
  const t = TONES[tone];
  return <Chip size={size} color={t.color} variant={t.variant} label={label ?? status} data-tone={tone} />;
}

/** What an upload field accepts, in words (rule AC29). */
export function uploadHint(types: string[], maxBytes: number, maxFiles = 1): string {
  const names = types.map((t) => ({ "image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WebP", "application/pdf": "PDF", "text/csv": "CSV", ".csv": "CSV" })[t] ?? t);
  const unique = [...new Set(names)];
  const list = unique.length > 1 ? `${unique.slice(0, -1).join(", ")} or ${unique[unique.length - 1] ?? ""}` : (unique[0] ?? "");
  const each = maxFiles > 1 ? ` each, up to ${String(maxFiles)} files` : "";
  return `${list}, at most ${sizeText(maxBytes)}${each}.`;
}

/** A file size as staff read it: KB below 1 MB, else MB with one decimal. */
export function sizeText(bytes: number): string {
  if (bytes < 1024 * 1024) return `${String(Math.ceil(bytes / 1024))} KB`;
  const tenths = Math.round((bytes / (1024 * 1024)) * 10);
  return `${String(Math.floor(tenths / 10))}${tenths % 10 ? `.${String(tenths % 10)}` : ""} MB`;
}
