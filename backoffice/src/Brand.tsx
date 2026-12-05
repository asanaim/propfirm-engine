import { Alert, Box, Button, Card, CardContent, CardHeader, MenuItem, Stack, TextField, Typography } from "@mui/material";
import { useState } from "react";
import { Title, usePermissions } from "react-admin";
import { ApiError } from "./api";
import { useBackOffice } from "./context";
import { useGet } from "./useGet";

export interface BrandView {
  name: string;
  ink: string;
  pip: string;
  paper: string;
  font: string;
  font_family: string;
  logo: string;
  logo_on_dark: string;
  tokens: Record<string, string> | null;
  fonts: string[];
}

type Fields = Pick<BrandView, "name" | "ink" | "pip" | "paper" | "font" | "logo" | "logo_on_dark">;

const COLOURS: { key: "ink" | "pip" | "paper"; label: string; explains: string }[] = [
  { key: "ink", label: "Ink", explains: "Text and buttons; the cards of the dark theme." },
  { key: "pip", label: "Pip", explains: "The accent dot; the buttons of the dark theme." },
  { key: "paper", label: "Paper", explains: "The light theme's background; text on buttons." },
];

const FONT_NAMES: Record<string, string> = {
  inter: "Inter",
  manrope: "Manrope",
  "dm-sans": "DM Sans",
  "ibm-plex-sans": "IBM Plex Sans",
  "source-sans-3": "Source Sans 3",
  "nunito-sans": "Nunito Sans",
  "plus-jakarta-sans": "Plus Jakarta Sans",
};

/** Whether a brand's fields are complete enough to propose (the engine
checks contrast and paths). */
export function brandReady(f: Fields, reason: string): boolean {
  const colour = /^#[0-9a-fA-F]{6}$/;
  return f.name.trim() !== "" && colour.test(f.ink) && colour.test(f.pip) && colour.test(f.paper) && f.logo !== "" && f.logo_on_dark !== "" && reason.trim() !== "";
}

/** Brand (rule AC30, D-15.18): the public site's name, colours, font and
logos, changed by tokens a second admin or owner approves. No raw CSS. */
export function BrandPage() {
  const { result, reload } = useGet<BrandView>("/site/brand");
  return (
    <Stack spacing={2.5} sx={{ mt: 2, mb: 4 }}>
      <Title title="Brand" />
      <Typography color="text.secondary">
        The name, colours, font and logos of the public site and the trader portal. Every shade the site draws is derived from the three colours, and a choice that would leave any text below WCAG AA contrast in either theme is refused.
      </Typography>
      {result.state === "loading" ? <Typography color="text.secondary">Loading…</Typography> : null}
      {result.state === "error" ? <Alert severity="error">{result.message}</Alert> : null}
      {result.state === "ready" ? <BrandForm key={JSON.stringify(result.data)} view={result.data} done={reload} /> : null}
    </Stack>
  );
}

function BrandForm({ view, done }: { view: BrandView; done: () => void }) {
  const { api } = useBackOffice();
  const { permissions } = usePermissions<string[]>();
  const canChange = Array.isArray(permissions) && permissions.includes("settings.change");
  const [f, setF] = useState<Fields>({ name: view.name, ink: view.ink, pip: view.pip, paper: view.paper, font: view.font, logo: view.logo, logo_on_dark: view.logo_on_dark });
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const set = (key: keyof Fields) => (e: { target: { value: string } }) => {
    setF({ ...f, [key]: e.target.value });
  };
  const propose = async () => {
    setBusy(true);
    setMessage(null);
    try {
      await api.put("/admin/brand", { ...f, reason: reason.trim() });
      setMessage({ ok: true, text: "Proposed. A second admin or owner approves it under Setting proposals." });
      done();
    } catch (exc) {
      setMessage({ ok: false, text: exc instanceof ApiError ? exc.message : "The proposal failed." });
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Card>
        <CardHeader slotProps={{ title: { component: "h2" } }} title="Tokens" subheader={view.tokens === null ? "The built-in look is in force." : "A brand of its own is in force."} />
        <CardContent sx={{ pt: 0 }}>
          <Stack spacing={2}>
            <TextField label="Name" value={f.name} disabled={!canChange} onChange={set("name")} helperText="Shown in page titles, the logo's label and social cards." slotProps={{ htmlInput: { maxLength: 40 } }} />
            <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
              {COLOURS.map((c) => (
                <Stack key={c.key} direction="row" spacing={1} sx={{ flex: 1, alignItems: "flex-start" }}>
                  <input type="color" aria-label={`${c.label} colour picker`} value={f[c.key]} disabled={!canChange} onChange={set(c.key)} style={{ width: 44, height: 44, border: 0, background: "none", padding: 0 }} />
                  <TextField label={c.label} value={f[c.key]} disabled={!canChange} onChange={set(c.key)} helperText={c.explains} sx={{ flex: 1 }} />
                </Stack>
              ))}
            </Stack>
            <TextField select label="Font" value={f.font} disabled={!canChange} onChange={set("font")} helperText="Open licence (SIL OFL) fonts the site serves itself." sx={{ maxWidth: 320 }}>
              {view.fonts.map((font) => <MenuItem key={font} value={font}>{FONT_NAMES[font] ?? font}</MenuItem>)}
            </TextField>
            <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
              <TextField label="Logo (light theme)" value={f.logo} disabled={!canChange} onChange={set("logo")} helperText="Path of an svg, png, jpg or webp image on the site, such as /brand/logo.svg" sx={{ flex: 1 }} />
              <TextField label="Logo (dark theme)" value={f.logo_on_dark} disabled={!canChange} onChange={set("logo_on_dark")} sx={{ flex: 1 }} />
            </Stack>
          </Stack>
        </CardContent>
      </Card>
      <Preview f={f} />
      {canChange ? (
        <Card>
          <CardContent>
            <Stack spacing={2}>
              <TextField label="Reason (kept with the record)" value={reason} onChange={(e) => { setReason(e.target.value); }} slotProps={{ htmlInput: { maxLength: 500 } }} />
              {message === null ? null : <Alert severity={message.ok ? "success" : "error"}>{message.text}</Alert>}
              <div>
                <Button variant="contained" disabled={busy || !brandReady(f, reason)} onClick={() => void propose()}>
                  Propose brand
                </Button>
              </div>
            </Stack>
          </CardContent>
        </Card>
      ) : null}
    </>
  );
}

/** The three colours as the site pairs them, in both themes. */
function Preview({ f }: { f: Fields }) {
  const box = { p: 2, borderRadius: 2, flex: 1, minWidth: 220 };
  const button = (bg: string, fg: string) => ({ typography: "body2", display: "inline-block", mt: 1.5, px: 2, py: 0.75, borderRadius: 999, bgcolor: bg, color: fg, fontWeight: 600 });
  return (
    <Card>
      <CardHeader slotProps={{ title: { component: "h2" } }} title="Preview" subheader="Text and buttons as the site pairs these colours." />
      <CardContent sx={{ pt: 0 }}>
        <Stack direction={{ xs: "column", md: "row" }} spacing={2} aria-label="Brand preview">
          <Box sx={{ ...box, bgcolor: f.paper, color: f.ink, border: "1px solid rgba(0,0,0,0.08)" }}>
            <Typography sx={{ fontWeight: 700 }}>{f.name || "Name"}</Typography>
            <Typography variant="body2">Light theme: ink text on paper.</Typography>
            <Box sx={button(f.ink, f.paper)}>Start a challenge</Box>
          </Box>
          <Box sx={{ ...box, bgcolor: f.ink, color: f.paper }}>
            <Typography sx={{ fontWeight: 700 }}>{f.name || "Name"}</Typography>
            <Typography variant="body2">Dark theme: paper text on ink.</Typography>
            <Box sx={button(f.pip, f.ink)}>Start a challenge</Box>
          </Box>
        </Stack>
      </CardContent>
    </Card>
  );
}
