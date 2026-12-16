import { Alert, Box, Button, Card, CardContent, CardHeader, Chip, FormControlLabel, Stack, Switch, Tab, Tabs, TextField, Typography } from "@mui/material";
import { useState } from "react";
import { Title } from "react-admin";
import { useSearchParams } from "react-router-dom";
import { ApiError } from "./api";
import { useBackOffice } from "./context";
import { sizeText, uploadHint } from "./status";
import { encodeFile } from "./Tickets";
import { useGet } from "./useGet";

interface Shape {
  fields: Record<string, number>;
  items: Record<string, number>;
  max_items: number;
  optional?: string[];
  images?: string[];
  figures?: string[];
  private?: string[];
  item_optional?: string[];
}
export interface SiteMode {
  maintenance: boolean;
  registration_open: boolean;
}
interface Section {
  section: string;
  fields: Record<string, string>;
  items: Record<string, string>[];
}
export interface SiteEditor {
  shapes: Record<string, Shape>;
  sections: Record<string, Section>;
  tokens: Record<string, string>;
  mode: SiteMode;
  /** the site's own words of a section the editor starts from (the questions, D-15.38; the About and payouts pages, D-15.40) */
  defaults?: Record<string, Section>;
}

const TITLES: Record<string, string> = {
  hero: "Top of the home page",
  challenges: "Challenges",
  how: "How it works",
  faq: "Questions traders ask (FAQ, up to 20)",
  about: "About page (/about, up to 10 items)",
  payouts: "How payouts work page (/how-payouts-work, up to 10 items)",
  kyc: "Identity check texts (KYC)",
  stats: "Statistics strip (live figures, or typed with evidence)",
  testimonials: "Testimonials (chosen by number, from traders' own, with consent)",
  partners: "Partner logos (with written permission on file)",
  seo: "Search and link previews (SEO)",
  contact: "Contact details",
  maintenance: "Maintenance page",
  registration_closed: "Registration closed page",
};
const TOKEN = /\{([a-z_]+)\}/g;

/** The text with each {token} filled as the site will show it. */
export function preview(text: string, tokens: Record<string, string>): string {
  return text.replace(TOKEN, (whole, name: string) => tokens[name] ?? whole);
}

function words(key: string): string {
  return key.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}

export function SectionEditor({ name, shape, data, onDone }: { name: string; shape: Shape; data: SiteEditor; onDone: () => void }) {
  const { api } = useBackOffice();
  const saved = data.sections[name];
  const own = data.defaults?.[name];
  const blank = (keys: Record<string, number>) => Object.fromEntries(Object.keys(keys).map((k) => [k, ""]));
  const [fields, setFields] = useState<Record<string, string>>(saved?.fields ?? own?.fields ?? blank(shape.fields));
  const [items, setItems] = useState<Record<string, string>[]>(saved?.items ?? own?.items ?? []);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const propose = async (): Promise<void> => {
    setBusy(true);
    setMessage(null);
    try {
      await api.put(`/admin/site/${name}`, { fields, items, reason });
      setMessage({ ok: true, text: "Proposed. A second admin or owner approves it under Setting proposals." });
      setReason("");
      onDone();
    } catch (exc) {
      setMessage({ ok: false, text: exc instanceof ApiError ? exc.message : "The proposal failed." });
    } finally {
      setBusy(false);
    }
  };

  const isImage = (key: string) => shape.images?.includes(key) ?? false;
  const field = (key: string, value: string, longest: number, set: (v: string) => void) => (
    <TextField
      key={key}
      label={words(key)}
      value={value}
      onChange={(e) => {
        set(e.target.value);
      }}
      helperText={
        key === "path"
          ? "A public page: /, /shop, /about, /how-payouts-work, /proof, /tools, /tools/symbols, /tools/reset, /tools/simulator or /legal/<page>"
          : key === "support_email"
            ? "Optional: shown in the website's footer as the support address"
          : key === "status_url"
            ? "Optional: the status page outside this server (UptimeRobot's public page, https://...), linked in the footer as System status"
          : key === "robots"
            ? "index (shown in search) or noindex; empty: index"
            : shape.item_optional?.includes(key) && value === ""
              ? "Optional: empty uses the site wide value"
              : shape.private?.includes(key)
          ? "Required: the record that backs this figure and where it is kept. Approvers see it; the public site never does (rule AC09)."
          : shape.figures?.includes(key)
            ? "A figure such as $500M+, 140+, 98% or 4.8/5"
            : isImage(key)
          ? "Optional: the path of an image on the site, such as /brand/closed.svg, or an address from the Images tab"
          : value.includes("{")
            ? `Shows: ${preview(value, data.tokens)}`
            : `${value.length.toString()}/${longest.toString()}`
      }
      slotProps={{ htmlInput: { maxLength: longest } }}
      multiline={longest > 100}
      fullWidth
    />
  );

  return (
    <Card>
      <CardHeader slotProps={{ title: { component: "h2" } }} title={TITLES[name] ?? words(name)} subheader={saved !== undefined ? "Approved text in force." : own !== undefined ? "The site's own words are shown until text is approved here; the form starts from them." : "The site's own words are shown until text is approved here."} />
      <CardContent sx={{ pt: 0 }}>
        <Stack spacing={2}>
          {Object.entries(shape.fields).map(([k, longest]) =>
            field(k, fields[k] ?? "", longest, (v) => {
              setFields({ ...fields, [k]: v });
            }),
          )}
          {shape.max_items > 0 ? (
            <Stack spacing={1.5}>
              <Typography sx={{ fontWeight: 600 }}>
                Items ({items.length.toString()} of {shape.max_items.toString()})
              </Typography>
              {items.map((item, i) => (
                <Box key={i} sx={{ p: 1.5, border: 1, borderColor: "divider", borderRadius: 2 }}>
                  <Stack spacing={1.5}>
                    {Object.entries(shape.items).map(([k, longest]) =>
                      field(k, item[k] ?? "", longest, (v) => {
                        setItems(items.map((it, j) => (j === i ? { ...it, [k]: v } : it)));
                      }),
                    )}
                    <div>
                      <Button size="small" color="inherit" onClick={() => { setItems(items.filter((_, j) => j !== i)); }}>
                        Remove item
                      </Button>
                    </div>
                  </Stack>
                </Box>
              ))}
              {items.length < shape.max_items ? (
                <div>
                  <Button size="small" onClick={() => { setItems([...items, blank(shape.items)]); }}>
                    Add item
                  </Button>
                </div>
              ) : null}
            </Stack>
          ) : null}
          <TextField label="Reason (kept with the record)" value={reason} onChange={(e) => { setReason(e.target.value); }} slotProps={{ htmlInput: { maxLength: 500 } }} />
          {message === null ? null : <Alert severity={message.ok ? "success" : "error"}>{message.text}</Alert>}
          <div>
            <Button variant="contained" disabled={busy || reason.trim() === ""} onClick={() => void propose()}>
              Propose
            </Button>
          </div>
        </Stack>
      </CardContent>
    </Card>
  );
}

/** Maintenance and registration (rules AC16, AC17): a proposal a second person approves. */
function ModeEditor({ mode, onDone }: { mode: SiteMode; onDone: () => void }) {
  const { api } = useBackOffice();
  const [maintenance, setMaintenance] = useState(mode.maintenance);
  const [open, setOpen] = useState(mode.registration_open);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const same = maintenance === mode.maintenance && open === mode.registration_open;
  const propose = async (): Promise<void> => {
    setBusy(true);
    setMessage(null);
    try {
      await api.put("/admin/site-mode", { maintenance, registration_open: open, reason });
      setMessage({ ok: true, text: "Proposed. A second admin or owner approves it under Setting proposals." });
      setReason("");
      onDone();
    } catch (exc) {
      setMessage({ ok: false, text: exc instanceof ApiError ? exc.message : "The proposal failed." });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card>
      <CardHeader
        slotProps={{ title: { component: "h2" } }}
        title="Maintenance and registration"
        subheader={`In force: ${mode.maintenance ? "under maintenance" : "open"}, registration ${mode.registration_open ? "open" : "closed"}. Maintenance stops new registrations and challenge sales; sign in, trading and payouts carry on.`}
      />
      <CardContent sx={{ pt: 0 }}>
        <Stack spacing={1.5}>
          <FormControlLabel control={<Switch checked={maintenance} onChange={(e) => { setMaintenance(e.target.checked); }} />} label="Maintenance mode" />
          <FormControlLabel control={<Switch checked={open} onChange={(e) => { setOpen(e.target.checked); }} />} label="Registration open" />
          <TextField label="Reason (kept with the record)" value={reason} onChange={(e) => { setReason(e.target.value); }} slotProps={{ htmlInput: { maxLength: 500 } }} />
          {message === null ? null : <Alert severity={message.ok ? "success" : "error"}>{message.text}</Alert>}
          <div>
            <Button variant="contained" disabled={busy || same || reason.trim() === ""} onClick={() => void propose()}>
              Propose
            </Button>
          </div>
        </Stack>
      </CardContent>
    </Card>
  );
}

export interface TestimonialRow {
  id: number;
  cif: string;
  quote: string;
  name: string;
  country: string;
  created_at: number;
  withdrawn_at: number | null;
}

/** The testimonials traders wrote (rule AC09): choose one by its number in
the Testimonials section; a withdrawn one cannot be shown. */
export function TestimonialList() {
  const { result } = useGet<TestimonialRow[]>("/admin/testimonials");
  return (
    <Card>
      <CardHeader slotProps={{ title: { component: "h2" } }} title="Testimonials written by traders" subheader="Each with the trader's consent on file. Put a number in the Testimonials section below to show it; the words and name come from the trader's record." />
      <CardContent sx={{ pt: 0 }}>
        {result.state === "loading" ? <Typography color="text.secondary">Loading…</Typography> : null}
        {result.state === "error" ? <Alert severity="error">{result.message}</Alert> : null}
        {result.state === "ready" && result.data.length === 0 ? <Typography color="text.secondary">None yet.</Typography> : null}
        {result.state === "ready" ? (
          <Stack spacing={1.5}>
            {result.data.map((t) => (
              <Box key={t.id}>
                <Typography variant="body2">
                  <strong>No. {t.id}</strong> {t.name}, {t.country} ({t.cif}){" "}
                  {t.withdrawn_at !== null ? <Chip size="small" label="withdrawn" /> : null}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  {t.quote}
                </Typography>
              </Box>
            ))}
          </Stack>
        ) : null}
      </CardContent>
    </Card>
  );
}

export interface SiteImage {
  address: string;
  sha256: string;
  name: string;
  mime: string;
  width: number;
  height: number;
  size: number;
  uploaded_by: string;
  uploaded_at: number;
  in_use: boolean;
}

export const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp"];
export const IMAGE_MAX = 2 * 1024 * 1024;

/** One uploaded image: a preview (loaded as data, which the Office's
content security policy allows), its address to copy into a section, and
whether an approved setting uses it. */
function ImageRow({ image }: { image: SiteImage }) {
  const { api } = useBackOffice();
  const [src, setSrc] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const file = image.address.slice(image.address.lastIndexOf("/") + 1);
  const [failed, setFailed] = useState<string | null>(null);
  const show = async (): Promise<void> => {
    try {
      const found = await api.get<{ mime: string; data: string }>(`/admin/site-images/${file}`);
      setSrc(`data:${found.mime};base64,${found.data}`);
    } catch (exc) {
      setFailed(exc instanceof ApiError ? exc.message : "The preview failed.");
    }
  };
  const copy = async (): Promise<void> => {
    try {
      await navigator.clipboard.writeText(image.address);
      setCopied(true);
    } catch {
      setFailed("Copying failed; select the address and copy it.");
    }
  };
  return (
    <Box>
      <Stack direction="row" spacing={1} sx={{ alignItems: "center", flexWrap: "wrap" }}>
        <Typography variant="body2">
          <strong>{image.name}</strong> {image.width}×{image.height}, {sizeText(image.size)}
        </Typography>
        <Chip size="small" variant={image.in_use ? "filled" : "outlined"} color={image.in_use ? "success" : "default"} label={image.in_use ? "on the site" : "not used"} />
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ wordBreak: "break-all" }}>
        {image.address}
      </Typography>
      <Stack direction="row" spacing={1} sx={{ mt: 0.5 }}>
        <Button size="small" onClick={() => void copy()}>
          {copied ? "Address copied" : "Copy address"}
        </Button>
        {src === null ? (
          <Button size="small" onClick={() => void show()}>
            Preview
          </Button>
        ) : null}
      </Stack>
      {failed === null ? null : <Alert severity="error">{failed}</Alert>}
      {src === null ? null : <Box component="img" src={src} alt={image.name} sx={{ display: "block", maxWidth: 320, maxHeight: 200, mt: 1, border: 1, borderColor: "divider" }} />}
    </Box>
  );
}

/** Images for the website (rule AC17, D-15.41): upload one, then put its
address in a section, the brand or a partner's logo and propose that as
usual. The upload alone publishes nothing: the site shows an image only
while an approved setting names it. */
export function ImageLibrary() {
  const { api } = useBackOffice();
  const { result, reload } = useGet<SiteImage[]>("/admin/site-images");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const upload = async (file: File): Promise<void> => {
    setMessage(null);
    if (!IMAGE_TYPES.includes(file.type)) {
      setMessage({ ok: false, text: "Upload a PNG, JPEG or WebP image. SVG is not taken." });
      return;
    }
    if (file.size > IMAGE_MAX) {
      setMessage({ ok: false, text: "An image is at most 2 MB." });
      return;
    }
    setBusy(true);
    try {
      const kept = await api.post<SiteImage & { new: boolean }>("/admin/site-images", await encodeFile(file));
      setMessage({ ok: true, text: `${kept.new ? "Uploaded" : "Already uploaded"}. Its address is ${kept.address}. Put it in a section and propose that change.` });
      reload();
    } catch (exc) {
      setMessage({ ok: false, text: exc instanceof ApiError ? exc.message : "The upload failed." });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card>
      <CardHeader
        slotProps={{ title: { component: "h2" } }}
        title="Images"
        subheader={`${uploadHint(IMAGE_TYPES, IMAGE_MAX)} At most 4096 pixels a side. Location and camera details are removed. An upload is not published: put its address in a section, a partner's logo or the brand and propose that; the site shows it once a second person approves.`}
      />
      <CardContent sx={{ pt: 0 }}>
        <Stack spacing={1.5}>
          <div>
            <Button variant="contained" component="label" disabled={busy}>
              Upload an image
              <input
                hidden
                type="file"
                accept={IMAGE_TYPES.join(",")}
                aria-label="Image file"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = "";
                  if (file !== undefined) void upload(file);
                }}
              />
            </Button>
          </div>
          {message === null ? null : <Alert severity={message.ok ? "success" : "error"}>{message.text}</Alert>}
          {result.state === "loading" ? <Typography color="text.secondary">Loading…</Typography> : null}
          {result.state === "error" ? <Alert severity="error">{result.message}</Alert> : null}
          {result.state === "ready" && result.data.length === 0 ? <Typography color="text.secondary">No images uploaded yet.</Typography> : null}
          {result.state === "ready" ? result.data.map((image) => <ImageRow key={image.sha256} image={image} />) : null}
        </Stack>
      </CardContent>
    </Card>
  );
}

/** The parts of the Website screen, each on its own tab and link
(/site?part=seo): content sections, the About and payouts pages (D-15.40),
search, identity texts, maintenance, uploaded images (D-15.41). */
export const PARTS = [
  { key: "content", label: "Content", sections: ["hero", "challenges", "how", "faq", "stats"] },
  { key: "pages", label: "About and payouts pages", sections: ["about", "payouts"] },
  { key: "claims", label: "Testimonials and partners", sections: ["testimonials", "partners"] },
  { key: "seo", label: "Search (SEO)", sections: ["seo"] },
  { key: "kyc", label: "Identity texts", sections: ["kyc"] },
  { key: "maintenance", label: "Maintenance", sections: ["maintenance", "registration_closed"] },
  { key: "images", label: "Images", sections: [] },
] as const;
export type PartKey = (typeof PARTS)[number]["key"];

export function partOf(value: string | null): PartKey {
  return PARTS.find((p) => p.key === value)?.key ?? "content";
}

/** The website's text (rules AC07, AC08): edit a section, see it filled,
propose it; a second person approves. Figures are tokens, never typed.
One part at a time, chosen by tab or by link. */
export function SiteEditorPage({ start }: { start?: PartKey }) {
  const { result, reload } = useGet<SiteEditor>("/admin/site");
  const [params, setParams] = useSearchParams();
  const part = partOf(params.get("part") ?? start ?? null);
  const shown: readonly string[] = PARTS.find((p) => p.key === part)?.sections ?? [];
  return (
    <Stack spacing={2.5} sx={{ mt: 2, mb: 4 }}>
      <Title title="Website" />
      <Tabs
        value={part}
        onChange={(_, value: PartKey) => {
          setParams(value === "content" ? {} : { part: value });
        }}
        aria-label="Website parts"
        variant="scrollable"
      >
        {PARTS.map((p) => (
          <Tab key={p.key} value={p.key} label={p.label} />
        ))}
      </Tabs>
      {part === "images" ? <ImageLibrary /> : null}
      {result.state === "loading" ? <p>Loading…</p> : null}
      {result.state === "error" ? <p role="alert">{result.message}</p> : null}
      {result.state === "ready" ? (
        <>
          {part === "maintenance" ? <ModeEditor key={JSON.stringify(result.data.mode)} mode={result.data.mode} onDone={reload} /> : null}
          {part === "content" ? (
            <Card>
              <CardHeader slotProps={{ title: { component: "h2" } }} title="Figures" subheader="Write a figure as its token, for example {max_split}. It is filled from the products in force, so the site never disagrees with them. Typed amounts and percentages are refused." />
              <CardContent sx={{ pt: 0 }}>
                <Stack direction="row" sx={{ flexWrap: "wrap", gap: 1 }}>
                  {Object.entries(result.data.tokens).map(([k, v]) => (
                    <Chip key={k} label={`{${k}} = ${v === "" ? "none" : v}`} variant="outlined" />
                  ))}
                </Stack>
              </CardContent>
            </Card>
          ) : null}
          {part === "claims" ? <TestimonialList /> : null}
          {Object.entries(result.data.shapes)
            .filter(([name]) => shown.includes(name))
            .map(([name, shape]) => (
              <SectionEditor key={`${name}:${JSON.stringify(result.data.sections[name] ?? null)}`} name={name} shape={shape} data={result.data} onDone={reload} />
            ))}
        </>
      ) : null}
    </Stack>
  );
}
