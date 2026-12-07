import { FormDialog, ListActions, NoMatch, searchText, useSearch } from "./list";
import { StatusPill } from "./status";
import { Alert, Button, Card, CardContent, CardHeader, Stack, Switch, Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography } from "@mui/material";
import { useState } from "react";
import { Title } from "react-admin";
import { ApiError } from "./api";
import { useBackOffice } from "./context";
import { usd } from "./Scaling";
import { useGet } from "./useGet";

export interface Code {
  code: string;
  discount_percent: string;
  on: boolean;
  valid: boolean;
  created_at: number;
  created_by: string | null;
  expires_at: number | null;
  max_uses: number | null;
  uses: number;
  paid: number;
  given_cents: number;
}

/** What to send for a new code; null fields left out. `ends` is a local
date (YYYY-MM-DD): the code ends at the start of that day, local time. */
/** Max uses as typed: empty (no cap) or a whole number 1 to 1,000,000 in
plain digits. Anything else ("1,000", "10.5") is refused, never sent as
no cap. */
export function maxUsesValid(text: string): boolean {
  const t = text.trim();
  if (t === "") return true;
  if (!/^[0-9]{1,7}$/.test(t)) return false;
  const n = Number(t);
  return n >= 1 && n <= 1_000_000;
}

export function newCode(code: string, percent: string, ends: string, maxUses: string, reason: string) {
  return {
    code: code.trim().toUpperCase(),
    discount_percent: percent.trim(),
    ...(ends === "" ? {} : { expires_at: new Date(`${ends}T00:00:00`).getTime() }),
    ...(maxUses.trim() === "" ? {} : { max_uses: Number(maxUses.trim()) }),
    reason: reason.trim(),
  };
}

function state(c: Code): { label: string; tone: "enabled" | "disabled" } {
  if (!c.on) return { label: "Off", tone: "disabled" };
  if (!c.valid) return { label: c.max_uses !== null && c.uses >= c.max_uses ? "Used up" : "Ended", tone: "disabled" };
  return { label: "Valid", tone: "enabled" };
}

/** Discount codes (D-14.14): create, switch, and see uses and what each
gave away. A code takes off at most the product's cap and only on a
first account. */
const codeText = (c: Code) => searchText(c.code, `${c.discount_percent} %`, state(c).label);

export function CouponsPage() {
  const { api } = useBackOffice();
  const { result, reload } = useGet<Code[]>("/staff/codes");
  const [form, setForm] = useState({ code: "", percent: "10", ends: "", maxUses: "", reason: "" });
  const [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [adding, setAdding] = useState(false);
  const search = useSearch(result.state === "ready" ? result.data : null, codeText);
  const run = async (path: string, body: unknown, done: string): Promise<boolean> => {
    setBusy(true);
    setMessage(null);
    try {
      await api.post(path, body);
      setMessage({ ok: true, text: done });
      reload();
      return true;
    } catch (exc) {
      setMessage({ ok: false, text: exc instanceof ApiError ? exc.message : "The request failed." });
      return false;
    } finally {
      setBusy(false);
    }
  };
  const ready = /^[A-Za-z0-9-]{3,32}$/.test(form.code.trim()) && form.percent.trim() !== "" && form.reason.trim() !== "" && maxUsesValid(form.maxUses);
  const field = (key: keyof typeof form) => (e: { target: { value: string } }) => {
    setForm({ ...form, [key]: e.target.value });
  };
  return (
    <Stack spacing={2.5} sx={{ mt: 2, mb: 4 }}>
      <Title title="Coupons" />
      {message ? <Alert severity={message.ok ? "success" : "error"}>{message.text}</Alert> : null}
      <FormDialog open={adding} title="New code" subheader="Valid on a first account only, up to each product's cap (10 %; none on Instant or Lite 10K)." onClose={() => { setAdding(false); }}>
        <TextField label="Code" value={form.code} onChange={field("code")} />
        <Stack direction="row" spacing={1.5}>
          <TextField label="Discount %" value={form.percent} onChange={field("percent")} sx={{ flex: 1 }} />
          <TextField label="Max uses" value={form.maxUses} onChange={field("maxUses")} error={!maxUsesValid(form.maxUses)} helperText={maxUsesValid(form.maxUses) ? "Empty: no cap" : "Whole number, digits only (1 to 1000000)"} sx={{ flex: 1 }} />
        </Stack>
        <TextField label="Ends" type="date" value={form.ends} onChange={field("ends")} slotProps={{ inputLabel: { shrink: true } }} />
        <TextField label="Reason" value={form.reason} onChange={field("reason")} />
        <div>
          <Button
            variant="contained"
            disabled={busy || !ready}
            onClick={() => {
              void run("/staff/codes", newCode(form.code, form.percent, form.ends, form.maxUses, form.reason), "Code created.").then((ok) => {
                if (!ok) return;
                setForm({ code: "", percent: "10", ends: "", maxUses: "", reason: "" });
                setAdding(false);
              });
            }}
          >
            Create
          </Button>
        </div>
      </FormDialog>
      <Card>
        <CardHeader title="Codes" action={<ListActions label="codes" query={search.query} onQuery={search.setQuery} onAdd={() => { setAdding(true); }} />} />
        <CardContent>
          <TextField label="Reason for a switch" value={why} onChange={(e) => { setWhy(e.target.value); }} size="small" fullWidth sx={{ mb: 1.5 }} helperText="Required to switch a code on or off; kept with the change." />
          {result.state === "loading" ? <Typography color="text.secondary">Loading…</Typography> : null}
          {result.state === "error" ? <Alert severity="error">The codes could not be read.</Alert> : null}
          {result.state === "ready" && result.data.length === 0 ? <Typography color="text.secondary">No codes yet.</Typography> : null}
          {result.state === "ready" && result.data.length > 0 ? (
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Code</TableCell>
                  <TableCell align="right">Off</TableCell>
                  <TableCell>State</TableCell>
                  <TableCell align="right">Uses</TableCell>
                  <TableCell align="right">Paid</TableCell>
                  <TableCell align="right">Given away</TableCell>
                  <TableCell>Ends</TableCell>
                  <TableCell>On</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {search.shown.map((c) => {
                  const s = state(c);
                  return (
                    <TableRow key={c.code}>
                      <TableCell sx={{ fontFamily: "monospace" }}>{c.code}</TableCell>
                      <TableCell align="right">{c.discount_percent} %</TableCell>
                      <TableCell>
                        <StatusPill status={s.tone} label={s.label} />
                      </TableCell>
                      <TableCell align="right">{c.max_uses === null ? c.uses : `${String(c.uses)} / ${String(c.max_uses)}`}</TableCell>
                      <TableCell align="right">{c.paid}</TableCell>
                      <TableCell align="right">{usd(c.given_cents)}</TableCell>
                      <TableCell>{c.expires_at === null ? "No end" : new Date(c.expires_at).toLocaleDateString()}</TableCell>
                      <TableCell>
                        <Switch
                          checked={c.on}
                          disabled={busy || why.trim() === ""}
                          slotProps={{ input: { "aria-label": `${c.code} on` } }}
                          onChange={(e) => {
                            const on = e.target.checked;
                            void run(`/staff/codes/${c.code}/switch`, { on, reason: why.trim() }, on ? `${c.code} is on.` : `${c.code} is off.`).then(() => {
                              setWhy("");
                            });
                          }}
                        />
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          ) : null}
          <NoMatch query={search.query} shown={search.shown.length} total={result.state === "ready" ? result.data.length : 0} />
        </CardContent>
      </Card>
    </Stack>
  );
}
