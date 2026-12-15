import { FormDialog, ListActions, searchText, useSearch } from "./list";
import { StatusPill } from "./status";
import { Alert, Button, Card, CardContent, CardHeader, MenuItem, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography } from "@mui/material";
import { useState } from "react";
import { Title } from "react-admin";
import { ApiError } from "./api";
import { useBackOffice } from "./context";
import { when } from "./format";
import { useGet } from "./useGet";
import { useInFlight } from "./useInFlight";

/** Incident records (outline M30, D-15.102): anyone on staff opens one and
builds its timeline; it moves open, contained, resolved, closed; a team lead
or above closes it once the review is written and every corrective action
is done. Nothing is edited or deleted: each fact is a new line. */

export const CLASSES = ["outage", "price", "rules", "market", "payments", "data_breach", "ddos", "vendor", "regulatory", "key_person", "other"] as const;
export const SEVERITIES = ["sev1", "sev2", "sev3"] as const;
export const NEXT: Record<string, string | null> = { open: "contained", contained: "resolved", resolved: "closed", closed: null };

export interface IncidentAction {
  no: number;
  text: string;
  owner: string;
  done_at: number | null;
  done_note: string | null;
}

export interface IncidentRow {
  ref: string;
  class: string;
  severity: string;
  title: string;
  opened_by: string;
  opened_at: number;
  started_at: number;
  status: string;
  commander: string | null;
  accounts: string[];
  actions: IncidentAction[];
  review: { root_cause: string; impact: string } | null;
  open_actions: number;
  timeline?: { id: number; kind: string; value: Record<string, unknown>; by: string; at: number }[];
}

/** One timeline line in words. */
export function line(kind: string, v: Record<string, unknown>): string {
  const s = (k: string) => (typeof v[k] === "string" || typeof v[k] === "number" ? String(v[k]) : "");
  switch (kind) {
    case "note":
      return s("text");
    case "status":
      return `Status: ${s("status")}. ${s("text")}`;
    case "severity":
      return `Severity: ${s("severity")}. ${s("text")}`;
    case "commander":
      return `Commander: ${s("commander")}`;
    case "account":
      return `Account affected: ${s("account")}`;
    case "action":
      return `Corrective action: ${s("text")} (owner ${s("owner")})`;
    case "action_done":
      return `Action ${s("no")} done: ${s("note")}`;
    case "review":
      return `Review. Root cause: ${s("root_cause")} Impact: ${s("impact")}`;
    default:
      return kind;
  }
}

/** What still stands between a resolved incident and its closing. */
export function blockers(i: IncidentRow): string[] {
  const out: string[] = [];
  if (i.status !== "resolved") out.push("resolve it first");
  if (i.review === null) out.push("write the review");
  if (i.open_actions > 0) out.push(`${String(i.open_actions)} corrective action(s) not done`);
  return out;
}

const rowText = (r: IncidentRow) => searchText(r.ref, r.title, r.class, r.severity, r.status, r.commander ?? "", ...r.accounts);

export function IncidentsPage() {
  const { api } = useBackOffice();
  const { result, reload } = useGet<IncidentRow[]>("/staff/incidents");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState({ class: "outage", severity: "sev2", title: "", text: "" });
  const [open, setOpen] = useState<IncidentRow | null>(null);
  const [entry, setEntry] = useState({ kind: "note", a: "", b: "" });
  const search = useSearch(result.state === "ready" ? result.data : null, rowText);
  const { busy, once } = useInFlight();

  async function show(ref: string) {
    try {
      setOpen(await api.get<IncidentRow>(`/staff/incidents/${ref}`));
    } catch (exc) {
      setMessage({ ok: false, text: exc instanceof ApiError ? exc.message : "The request failed." });
    }
  }

  async function send(path: string, body: unknown, done: string, after?: string): Promise<boolean> {
    const sent = await once(async () => {
      setMessage(null);
      try {
        await api.post(path, body);
        setMessage({ ok: true, text: done });
        reload();
        if (after) await show(after);
        return true;
      } catch (exc) {
        setMessage({ ok: false, text: exc instanceof ApiError ? exc.message : "The request failed." });
        return false;
      }
    });
    return sent ?? false;
  }

  function entryBody(i: IncidentRow): { kind: string; value: Record<string, unknown> } | null {
    const a = entry.a.trim();
    const b = entry.b.trim();
    switch (entry.kind) {
      case "note":
        return a ? { kind: "note", value: { text: a } } : null;
      case "status":
        return NEXT[i.status] && a.length >= 3 ? { kind: "status", value: { status: NEXT[i.status], text: a } } : null;
      case "commander":
        return a ? { kind: "commander", value: { commander: a } } : null;
      case "account":
        return /^ACC[0-9]{8}$/.test(a) ? { kind: "account", value: { account: a } } : null;
      case "action":
        return a.length >= 3 && b ? { kind: "action", value: { text: a, owner: b } } : null;
      case "action_done":
        return /^[0-9]+$/.test(a) && b.length >= 3 ? { kind: "action_done", value: { no: Number(a), note: b } } : null;
      case "review":
        return a.length >= 10 && b.length >= 10 ? { kind: "review", value: { root_cause: a, impact: b } } : null;
      default:
        return null;
    }
  }

  const labels: Record<string, [string, string | null]> = {
    note: ["What happened, what was done", null],
    status: ["Why it moves on", null],
    commander: ["New commander", null],
    account: ["Account (ACCnnnnnnnn)", null],
    action: ["Corrective action", "Owner"],
    action_done: ["Action number", "What was done"],
    review: ["Root cause", "Impact on traders"],
  };
  const [first, second] = labels[entry.kind] ?? ["", null];

  return (
    <Stack spacing={2.5} sx={{ mt: 2, mb: 4 }}>
      <Title title="Incidents" />
      {message && !adding ? <Alert severity={message.ok ? "success" : "error"}>{message.text}</Alert> : null}
      <FormDialog open={adding} title="Open an incident" subheader="Anything that stops traders trading, paying or being paid, or puts money or data at risk. You are its commander until another is named." onClose={() => { setAdding(false); }}>
        {adding && message ? <Alert severity={message.ok ? "success" : "error"}>{message.text}</Alert> : null}
        <TextField select label="Class" value={draft.class} onChange={(e) => { setDraft({ ...draft, class: e.target.value }); }}>
          {CLASSES.map((c) => <MenuItem key={c} value={c}>{c.replace("_", " ")}</MenuItem>)}
        </TextField>
        <TextField select label="Severity" value={draft.severity} helperText="sev1: traders cannot trade or be paid" onChange={(e) => { setDraft({ ...draft, severity: e.target.value }); }}>
          {SEVERITIES.map((s) => <MenuItem key={s} value={s}>{s}</MenuItem>)}
        </TextField>
        <TextField label="Title" value={draft.title} onChange={(e) => { setDraft({ ...draft, title: e.target.value }); }} />
        <TextField label="What is known" multiline minRows={3} value={draft.text} onChange={(e) => { setDraft({ ...draft, text: e.target.value }); }} />
        <div>
          <Button
            variant="contained"
            disabled={busy || draft.title.trim().length < 3 || draft.text.trim().length < 3}
            onClick={() => {
              const body = { ...draft, title: draft.title.trim(), text: draft.text.trim(), started_at: Date.now() };
              void send("/staff/incidents", body, "Incident opened.").then((ok) => {
                if (!ok) return;
                setDraft({ class: "outage", severity: "sev2", title: "", text: "" });
                setAdding(false);
              });
            }}
          >
            Open
          </Button>
        </div>
      </FormDialog>
      <Card>
        <CardHeader title="Incidents" action={<ListActions label="incidents" query={search.query} onQuery={search.setQuery} addLabel="Open an incident" onAdd={() => { setMessage(null); setAdding(true); }} />} />
        <CardContent sx={{ pt: 0 }}>
          {result.state === "loading" ? <Typography color="text.secondary">Loading…</Typography> : null}
          {result.state === "error" ? <Alert severity="error">{result.message}</Alert> : null}
          {result.state === "ready" ? (
            <Table size="small">
              <TableHead>
                <TableRow>
                  <TableCell>Ref.</TableCell>
                  <TableCell>Opened</TableCell>
                  <TableCell>Class</TableCell>
                  <TableCell>Severity</TableCell>
                  <TableCell>Title</TableCell>
                  <TableCell>Commander</TableCell>
                  <TableCell>Status</TableCell>
                  <TableCell>Open actions</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {search.shown.map((r) => (
                  <TableRow key={r.ref} hover sx={{ cursor: "pointer" }} onClick={() => void show(r.ref)}>
                    <TableCell>{r.ref}</TableCell>
                    <TableCell>{when(r.opened_at)}</TableCell>
                    <TableCell>{r.class.replace("_", " ")}</TableCell>
                    <TableCell>{r.severity}</TableCell>
                    <TableCell>{r.title}</TableCell>
                    <TableCell>{r.commander ?? ""}</TableCell>
                    <TableCell><StatusPill status={r.status} /></TableCell>
                    <TableCell>{r.open_actions}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : null}
        </CardContent>
      </Card>
      {open ? (
        <Card>
          <CardHeader title={`${open.ref}: ${open.title}`} subheader={`${open.severity}, ${open.class.replace("_", " ")}, began ${when(open.started_at)}, ${open.status}${open.commander ? `, commander ${open.commander}` : ""}`} />
          <CardContent>
            <Stack spacing={1.5}>
              {open.status === "resolved" && blockers(open).length > 0 ? <Alert severity="info">Before closing: {blockers(open).join("; ")}.</Alert> : null}
              <Table size="small">
                <TableBody>
                  {(open.timeline ?? []).map((e) => (
                    <TableRow key={e.id}>
                      <TableCell sx={{ whiteSpace: "nowrap" }}>{when(e.at)}</TableCell>
                      <TableCell>{e.by}</TableCell>
                      <TableCell>{line(e.kind, e.value)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              {open.status !== "closed" ? (
                <Stack direction={{ xs: "column", md: "row" }} spacing={1}>
                  <TextField select size="small" label="Add" value={entry.kind} sx={{ minWidth: 190 }} onChange={(e) => { setEntry({ kind: e.target.value, a: "", b: "" }); }}>
                    <MenuItem value="note">Note</MenuItem>
                    <MenuItem value="status" disabled={!NEXT[open.status]}>Move to {NEXT[open.status] ?? "-"}</MenuItem>
                    <MenuItem value="commander">Commander</MenuItem>
                    <MenuItem value="account">Account affected</MenuItem>
                    <MenuItem value="action">Corrective action</MenuItem>
                    <MenuItem value="action_done">Action done</MenuItem>
                    <MenuItem value="review" disabled={open.status !== "resolved" || open.review !== null}>Review</MenuItem>
                  </TextField>
                  <TextField size="small" fullWidth multiline label={first} value={entry.a} onChange={(e) => { setEntry({ ...entry, a: e.target.value }); }} />
                  {second ? <TextField size="small" fullWidth multiline label={second} value={entry.b} onChange={(e) => { setEntry({ ...entry, b: e.target.value }); }} /> : null}
                  <Button
                    variant="contained"
                    disabled={busy || entryBody(open) === null}
                    onClick={() => {
                      const body = entryBody(open);
                      if (body === null) return;
                      void send(`/staff/incidents/${open.ref}/events`, body, "Added.", open.ref).then((ok) => {
                        if (ok) setEntry({ kind: "note", a: "", b: "" });
                      });
                    }}
                  >
                    Add
                  </Button>
                </Stack>
              ) : null}
            </Stack>
          </CardContent>
        </Card>
      ) : null}
    </Stack>
  );
}
