import { Alert, Button, Card, CardContent, CardHeader, FormControlLabel, LinearProgress, MenuItem, Stack, Switch, Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography } from "@mui/material";
import { useState } from "react";
import { Title, usePermissions } from "react-admin";
import { ApiError } from "./api";
import { useBackOffice } from "./context";
import { FormDialog, ListActions, matches, NoMatch, searchText, useSearch } from "./list";
import { StatusPill } from "./status";
import { useGet } from "./useGet";

export interface LanguageRow {
  code: string;
  name: string;
  native: string;
  direction: "ltr" | "rtl";
  enabled: boolean;
  translated: number;
  keys: number;
}

export interface LanguagesView {
  default: string;
  /** the portal's own texts */
  keys: string[];
  /** the approved website words (rule AC07), where each is shown */
  site_keys?: { where: string; text: string }[];
  languages: LanguageRow[];
}

/** Every text to translate: the website's approved words first (where they
are shown), then the portal's, each once. */
export function textsToTranslate(view: LanguagesView): { key: string; where: string | null }[] {
  const site = (view.site_keys ?? []).map((w) => ({ key: w.text, where: w.where }));
  const seen = new Set(site.map((w) => w.key));
  return [...site, ...view.keys.filter((k) => !seen.has(k)).map((k) => ({ key: k, where: null }))];
}

interface Details {
  code: string;
  name: string;
  native: string;
  direction: "ltr" | "rtl";
  enabled: boolean;
  texts: Record<string, string>;
}

const PLACEHOLDER = /\{[a-z_][a-z0-9_]*\}/g;
const CODE = /^[a-z]{2,3}(-[A-Z]{2}|-[A-Z][a-z]{3})?$/;

/** The placeholders a translation must keep, as written in the English. */
export function placeholders(text: string): string[] {
  return (text.match(PLACEHOLDER) ?? []).sort();
}

/** What is wrong with one translation before the engine checks it (the
engine's check is the rule; this one only spares a round trip). */
export function problem(key: string, text: string): string | null {
  if (text.trim() === "") return null; // untranslated: the portal shows the English
  if (/[<>]/.test(text)) return "No < or >.";
  if (placeholders(key).join() !== placeholders(text).join()) return `Keep ${placeholders(key).join(" ") || "no placeholders"}.`;
  return null;
}

/** Whether a language's own fields are complete enough to propose. */
export function languageReady(code: string, name: string, native: string, reason: string): boolean {
  return CODE.test(code) && code !== "en" && !code.startsWith("en-") && name.trim() !== "" && native.trim() !== "" && reason.trim() !== "";
}

const rowText = (l: LanguageRow) => searchText(l.code, l.name, l.native, l.enabled ? "on" : "off");

/** Languages (rule AC18, D-15.23): the languages traders may choose
besides English, and their translations of the portal's texts. Each change
is a proposal a second admin or owner approves; a language is switched
off, never deleted. */
export function LanguagesPage() {
  const { result, reload } = useGet<LanguagesView>("/admin/languages");
  const { permissions } = usePermissions<string[]>();
  const canChange = Array.isArray(permissions) && permissions.includes("settings.change");
  const [editing, setEditing] = useState<Details | null>(null);
  const [translating, setTranslating] = useState<Details | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const { api } = useBackOffice();
  const search = useSearch(result.state === "ready" ? result.data.languages : null, rowText);
  const open = async (code: string, then: (d: Details) => void) => {
    try {
      then(await api.get<Details>(`/admin/languages/${encodeURIComponent(code)}`));
    } catch (exc) {
      setMessage(exc instanceof ApiError ? exc.message : "The language could not be read.");
    }
  };
  const proposed = () => {
    setEditing(null);
    setTranslating(null);
    setMessage("Proposed. A second admin or owner approves it under Setting proposals.");
    reload();
  };
  return (
    <Stack spacing={2.5} sx={{ mt: 2, mb: 4 }}>
      <Title title="Languages" />
      <Typography color="text.secondary">
        The portal is written in English, which is always offered. Each language added here appears on the portal's picker once approved and switched on. A text not yet translated shows in English. A translation must keep the placeholders in braces and the same figures, and may not contain markup. The approved website sections are translated here too; when a section's English is changed, its old translation no longer applies until the new words are translated. Policy pages and emails stay in English, the version that binds.
      </Typography>
      {message === null ? null : <Alert severity={message.startsWith("Proposed") ? "success" : "error"}>{message}</Alert>}
      {result.state === "loading" ? <Typography color="text.secondary">Loading…</Typography> : null}
      {result.state === "error" ? <Alert severity="error">{result.message}</Alert> : null}
      {result.state === "ready" ? (
        <Card>
          <CardHeader title="Languages" action={<ListActions label="languages" query={search.query} onQuery={search.setQuery} {...(canChange ? { onAdd: () => { setEditing({ code: "", name: "", native: "", direction: "ltr", enabled: false, texts: {} }); } } : {})} />} />
          <CardContent>
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Name</TableCell>
                  <TableCell>Code</TableCell>
                  <TableCell>On the picker as</TableCell>
                  <TableCell>Translated</TableCell>
                  <TableCell>State</TableCell>
                  <TableCell align="right">Actions</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {search.query.trim() === "" || matches("english en default", search.query) ? (
                  <TableRow>
                    <TableCell>English</TableCell>
                    <TableCell sx={{ fontFamily: "monospace" }}>en</TableCell>
                    <TableCell>English</TableCell>
                    <TableCell>The source text</TableCell>
                    <TableCell><StatusPill status="enabled" label="Default" /></TableCell>
                    <TableCell />
                  </TableRow>
                ) : null}
                {search.shown.map((l) => (
                  <TableRow key={l.code}>
                    <TableCell>{l.name}</TableCell>
                    <TableCell sx={{ fontFamily: "monospace" }}>{l.code}</TableCell>
                    <TableCell lang={l.code} dir={l.direction}>{l.native}</TableCell>
                    <TableCell sx={{ minWidth: 140 }}>
                      {l.translated} of {l.keys}
                      <LinearProgress variant="determinate" value={l.keys === 0 ? 0 : (100 * l.translated) / l.keys} aria-label={`${l.name} translated`} />
                    </TableCell>
                    <TableCell><StatusPill status={l.enabled ? "enabled" : "disabled"} label={l.enabled ? "On" : "Off"} /></TableCell>
                    <TableCell align="right">
                      <Stack direction="row" spacing={1} sx={{ justifyContent: "flex-end" }}>
                        <Button size="small" variant="outlined" onClick={() => void open(l.code, setTranslating)}>{canChange ? "Translate" : "Translations"}</Button>
                        {canChange ? <Button size="small" variant="outlined" onClick={() => void open(l.code, setEditing)}>Edit</Button> : null}
                      </Stack>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            <NoMatch query={search.query} shown={search.shown.length} total={result.data.languages.length} />
          </CardContent>
        </Card>
      ) : null}
      {editing === null ? null : <LanguageForm start={editing} isNew={editing.code === ""} onClose={() => { setEditing(null); }} onDone={proposed} />}
      {translating === null || result.state !== "ready" ? null : <TranslateForm language={translating} entries={textsToTranslate(result.data)} canChange={canChange} onClose={() => { setTranslating(null); }} onDone={proposed} />}
    </Stack>
  );
}

async function propose(api: ReturnType<typeof useBackOffice>["api"], d: Details, reason: string): Promise<string | null> {
  try {
    await api.put(`/admin/languages/${encodeURIComponent(d.code)}`, { name: d.name.trim(), native: d.native.trim(), direction: d.direction, enabled: d.enabled, texts: d.texts, reason: reason.trim() });
    return null;
  } catch (exc) {
    return exc instanceof ApiError ? exc.message : "The proposal failed.";
  }
}

/** Add a language, or change its names, direction or whether it is on;
its translations are kept as they are. */
function LanguageForm({ start, isNew, onClose, onDone }: { start: Details; isNew: boolean; onClose: () => void; onDone: () => void }) {
  const { api } = useBackOffice();
  const [d, setD] = useState<Details>(start);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const field = (key: "code" | "name" | "native") => (e: { target: { value: string } }) => {
    setD({ ...d, [key]: e.target.value });
  };
  return (
    <FormDialog open title={isNew ? "New language" : `Edit ${start.name}`} subheader="Added switched off until its translations are ready; switch it on to offer it." onClose={onClose}>
      <TextField label="Code" value={d.code} disabled={!isNew} onChange={field("code")} helperText="A language code: bn, ar, ur, hi, pt-BR, zh-Hant." />
      <TextField label="Name" value={d.name} onChange={field("name")} helperText="In English, for staff: Bangla." slotProps={{ htmlInput: { maxLength: 40 } }} />
      <TextField label="Name on the picker" value={d.native} onChange={field("native")} helperText="As its speakers write it: বাংলা." slotProps={{ htmlInput: { maxLength: 40 } }} />
      <TextField select label="Writing direction" value={d.direction} onChange={(e) => { setD({ ...d, direction: e.target.value === "rtl" ? "rtl" : "ltr" }); }}>
        <MenuItem value="ltr">Left to right</MenuItem>
        <MenuItem value="rtl">Right to left (Arabic, Urdu, Persian, Hebrew)</MenuItem>
      </TextField>
      <FormControlLabel control={<Switch checked={d.enabled} onChange={(e) => { setD({ ...d, enabled: e.target.checked }); }} />} label="Offered on the picker" />
      <TextField label="Reason (kept with the record)" value={reason} onChange={(e) => { setReason(e.target.value); }} slotProps={{ htmlInput: { maxLength: 500 } }} />
      {error === null ? null : <Alert severity="error">{error}</Alert>}
      <div>
        <Button
          variant="contained"
          disabled={busy || !languageReady(d.code, d.name, d.native, reason)}
          onClick={() => {
            setBusy(true);
            void propose(api, d, reason).then((failed) => {
              setBusy(false);
              if (failed === null) onDone();
              else setError(failed);
            });
          }}
        >
          Propose
        </Button>
      </div>
    </FormDialog>
  );
}

/** Every text the portal shows, with its translation in this language. */
function TranslateForm({ language, entries, canChange, onClose, onDone }: { language: Details; entries: { key: string; where: string | null }[]; canChange: boolean; onClose: () => void; onDone: () => void }) {
  const { api } = useBackOffice();
  const keys = entries.map((e) => e.key);
  const where = new Map(entries.map((e) => [e.key, e.where]));
  const [texts, setTexts] = useState<Record<string, string>>(() => Object.fromEntries(keys.map((k) => [k, language.texts[k] ?? ""])));
  const [missingOnly, setMissingOnly] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const search = useSearch(keys, (k) => searchText(k, texts[k]));
  const shown = search.shown.filter((k) => !missingOnly || (texts[k] ?? "").trim() === "");
  const problems = keys.map((k) => problem(k, texts[k] ?? "")).filter((p) => p !== null);
  const done = keys.filter((k) => (texts[k] ?? "").trim() !== "").length;
  return (
    <FormDialog open title={`${language.name}: translations`} subheader={`${String(done)} of ${String(keys.length)} texts translated. Empty ones show in English.`} onClose={onClose}>
      <Stack direction="row" spacing={2} sx={{ alignItems: "center" }}>
        <ListActions label="texts" query={search.query} onQuery={search.setQuery} />
        <FormControlLabel control={<Switch checked={missingOnly} onChange={(e) => { setMissingOnly(e.target.checked); }} />} label="Untranslated only" />
      </Stack>
      {shown.map((k) => {
        const issue = problem(k, texts[k] ?? "");
        return (
          <TextField
            key={k}
            label={k}
            value={texts[k] ?? ""}
            disabled={!canChange}
            multiline
            error={issue !== null}
            helperText={issue ?? ([where.get(k) === null || where.get(k) === undefined ? null : `Website: ${String(where.get(k))}`, placeholders(k).length > 0 ? `Keep ${placeholders(k).join(" ")}` : null].filter((x) => x !== null).join(". ") || undefined)}
            onChange={(e) => { setTexts({ ...texts, [k]: e.target.value }); }}
            slotProps={{ htmlInput: { lang: language.code, dir: language.direction, maxLength: 1000 } }}
          />
        );
      })}
      <NoMatch query={search.query} shown={shown.length} total={keys.length} />
      {canChange ? (
        <>
          <TextField label="Reason (kept with the record)" value={reason} onChange={(e) => { setReason(e.target.value); }} slotProps={{ htmlInput: { maxLength: 500 } }} />
          {error === null ? null : <Alert severity="error">{error}</Alert>}
          <div>
            <Button
              variant="contained"
              disabled={busy || problems.length > 0 || reason.trim() === ""}
              onClick={() => {
                setBusy(true);
                void propose(api, { ...language, texts }, reason).then((failed) => {
                  setBusy(false);
                  if (failed === null) onDone();
                  else setError(failed);
                });
              }}
            >
              Propose translations
            </Button>
          </div>
        </>
      ) : null}
    </FormDialog>
  );
}
