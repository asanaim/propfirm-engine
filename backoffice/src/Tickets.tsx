import { ListActions, searchText, useSearch } from "./list";
import { sizeText, uploadHint } from "./status";
import { Alert, Button, Card, CardContent, CardHeader, Chip, MenuItem, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, ToggleButton, ToggleButtonGroup, Typography } from "@mui/material";
import { useState } from "react";
import { Title } from "react-admin";
import { useSearchParams } from "react-router-dom";
import { ApiError } from "./api";
import { useBackOffice } from "./context";
import { when } from "./format";
import { useGet } from "./useGet";
import { downloadBlob } from "./download";

export type TicketStatus = "pending" | "answered" | "closed";
export type DisputeStage = "open" | "decided" | "appealed" | "final";

export interface TicketRow {
  tkt: string;
  cif: string;
  category: string;
  subject: string;
  acc: string | null;
  po: string | null;
  created_at: number;
  last_at: number;
  status: TicketStatus;
  dispute: DisputeStage | null;
  assignee: string | null;
}

export interface TicketFile {
  id: number;
  name: string;
  mime: string;
  size: number;
  sha256?: string;
}

export interface TicketDetail extends TicketRow {
  appeal_until: number | null;
  appealable: boolean;
  messages: { id: number; from: "staff" | "trader"; author: string; body: string; at: number; files: TicketFile[] }[];
  steps: { kind: string; at: number; outcome: string | null; actor?: string }[];
}

export const CATEGORY: Record<string, string> = {
  general: "General",
  billing: "Billing",
  technical: "Technical",
  rules: "Rules",
  kyc: "Identity check",
  payout: "Payout",
  access: "Sign-in and access",
  complaint: "Complaint",
  breach_dispute: "Breach dispute",
  payout_dispute: "Payout dispute",
};

const STATUS_COLOR = { pending: "warning", answered: "info", closed: "default" } as const;
const MAX_FILE = 4 * 1024 * 1024;

/** A file as the API takes it: its name and its bytes in base64. */
export async function encodeFile(file: File): Promise<{ name: string; data: string }> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let text = "";
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return { name: file.name, data: btoa(text) };
}

/** Saves a ticket file (sent as base64) as a download, never opened in the page. */
export function saveFile(file: { name: string; mime: string; data: string }): void {
  const raw = atob(file.data);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
  downloadBlob(new Blob([bytes], { type: file.mime }), file.name);
}

/** The dispute's next step and who takes it, in words. */
export function disputeNote(stage: DisputeStage | null, category: string): string | null {
  if (stage === null) return null;
  const desk = category === "breach_dispute" ? "risk" : "payouts";
  if (stage === "open") return `Waiting for a decision by a ${desk} specialist.`;
  if (stage === "decided") return "Decided. The trader may appeal once.";
  if (stage === "appealed") return `Appealed: a ${desk} team lead who did not decide it decides now. That decision is final.`;
  return "Final: the appeal is decided.";
}

/** Support tickets (rule AC21; D-15.7): the queue by status, one thread with
its files, reply, take, close and reopen; disputes decided by the desk that
made the call, appeals by its team lead. A reversal or remedy is then made
through the approval flows. */
const ticketText = (t: TicketRow) => searchText(t.tkt, t.cif, t.category, t.subject, t.acc, t.po, t.status);

export function TicketsPage() {
  const [params, setParams] = useSearchParams();
  const open = params.get("open");
  const [status, setStatus] = useState<TicketStatus | "all">("pending");
  const { result } = useGet<TicketRow[]>(status === "all" ? "/staff/tickets" : `/staff/tickets?status=${status}`);
  const search = useSearch(result.state === "ready" ? result.data : null, ticketText);
  return (
    <Stack spacing={2.5} sx={{ mt: 2, mb: 4 }}>
      <Title title="Support tickets" />
      {open !== null && /^TKT[0-9]{8}$/.test(open) ? (
        <TicketView
          key={open}
          tkt={open}
          onBack={() => {
            setParams({});
          }}
        />
      ) : (
        <>
          <Stack direction="row" spacing={2} sx={{ alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", rowGap: 1 }}>
          <ToggleButtonGroup
            size="small"
            exclusive
            value={status}
            onChange={(_, v: TicketStatus | "all" | null) => {
              if (v !== null) setStatus(v);
            }}
          >
            <ToggleButton value="pending">Pending</ToggleButton>
            <ToggleButton value="answered">Answered</ToggleButton>
            <ToggleButton value="closed">Closed</ToggleButton>
            <ToggleButton value="all">All</ToggleButton>
          </ToggleButtonGroup>
          <ListActions label="tickets" query={search.query} onQuery={search.setQuery} />
          </Stack>
          {result.state === "loading" ? <Typography color="text.secondary">Loading…</Typography> : null}
          {result.state === "error" ? <Alert severity="error">{result.message}</Alert> : null}
          {result.state === "ready" && result.data.length === 0 ? <Typography color="text.secondary">No tickets here.</Typography> : null}
          {result.state === "ready" && result.data.length > 0 ? (
            <Card>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Ticket</TableCell>
                    <TableCell>Subject</TableCell>
                    <TableCell>Customer</TableCell>
                    <TableCell>Status</TableCell>
                    <TableCell>Taken by</TableCell>
                    <TableCell>Last message</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {search.shown.map((t) => (
                    <TableRow
                      key={t.tkt}
                      hover
                      sx={{ cursor: "pointer" }}
                      onClick={() => {
                        setParams({ open: t.tkt });
                      }}
                    >
                      <TableCell>{t.tkt}</TableCell>
                      <TableCell>
                        {t.subject}
                        <Typography variant="body2" color="text.secondary">
                          {CATEGORY[t.category] ?? t.category}
                          {t.dispute !== null ? `, ${t.dispute}` : ""}
                        </Typography>
                      </TableCell>
                      <TableCell>{t.cif}</TableCell>
                      <TableCell>
                        <Chip size="small" color={STATUS_COLOR[t.status]} label={t.status} />
                      </TableCell>
                      <TableCell>{t.assignee ?? ""}</TableCell>
                      <TableCell>{when(t.last_at)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </Card>
          ) : null}
        </>
      )}
    </Stack>
  );
}

function TicketView({ tkt, onBack }: { tkt: string; onBack: () => void }) {
  const { api } = useBackOffice();
  const { result, reload } = useGet<TicketDetail>(`/staff/tickets/${tkt}`);
  const [reply, setReply] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [leftOut, setLeftOut] = useState<string[]>([]);
  const [outcome, setOutcome] = useState("upheld");
  const [rationale, setRationale] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function act(run: () => Promise<unknown>, done: string) {
    setBusy(true);
    setMessage(null);
    try {
      await run();
      setMessage({ ok: true, text: done });
      reload();
      return true;
    } catch (exc) {
      setMessage({ ok: false, text: exc instanceof ApiError ? exc.message : "The request failed." });
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function download(id: number) {
    try {
      saveFile(await api.get<{ name: string; mime: string; data: string }>(`/staff/tickets/${tkt}/files/${String(id)}`));
    } catch (exc) {
      setMessage({ ok: false, text: exc instanceof ApiError ? exc.message : "The file did not load." });
    }
  }

  if (result.state === "loading") return <Typography color="text.secondary">Loading…</Typography>;
  if (result.state === "error") return <Alert severity="error">{result.message}</Alert>;
  const t = result.data;
  const decidable = t.dispute === "open" || t.dispute === "appealed";
  const tooBig = files.some((f) => f.size > MAX_FILE);
  return (
    <>
      <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
        <Button onClick={onBack}>All tickets</Button>
        <Typography variant="h6" sx={{ flex: 1 }}>
          {t.tkt}: {t.subject}
        </Typography>
        <Chip size="small" color={STATUS_COLOR[t.status]} label={t.status} />
      </Stack>
      <Typography color="text.secondary">
        {CATEGORY[t.category] ?? t.category}, {t.cif}
        {t.acc !== null ? `, ${t.acc}` : ""}
        {t.po !== null ? `, ${t.po}` : ""}. Opened {when(t.created_at)}
        {t.assignee !== null ? `; taken by ${t.assignee}` : ""}.
      </Typography>
      {message ? <Alert severity={message.ok ? "success" : "error"}>{message.text}</Alert> : null}
      <Stack direction="row" spacing={1}>
        <Button disabled={busy} onClick={() => void act(() => api.post(`/staff/tickets/${tkt}/take`), "Taken: it is yours to answer.")}>
          Take
        </Button>
        {t.status === "closed" ? (
          <Button disabled={busy || t.dispute === "final"} onClick={() => void act(() => api.post(`/staff/tickets/${tkt}/reopen`), "Reopened.")}>
            Reopen
          </Button>
        ) : (
          <Button disabled={busy} onClick={() => void act(() => api.post(`/staff/tickets/${tkt}/close`), "Closed.")}>
            Close
          </Button>
        )}
      </Stack>
      <Card>
        <CardContent>
          <Stack spacing={2}>
            {t.messages.map((m) => (
              <div key={m.id}>
                <Typography variant="body2" color="text.secondary">
                  {m.from === "staff" ? m.author : `Trader (${m.author})`}, {when(m.at)}
                </Typography>
                <Typography sx={{ whiteSpace: "pre-wrap" }}>{m.body}</Typography>
                {m.files.map((f) => (
                  <Button key={f.id} size="small" onClick={() => void download(f.id)}>
                    {f.name} ({Math.ceil(f.size / 1024).toString()} KB)
                  </Button>
                ))}
              </div>
            ))}
          </Stack>
        </CardContent>
      </Card>
      {t.dispute !== null ? (
        <Card>
          <CardHeader title="Dispute" subheader={disputeNote(t.dispute, t.category)} />
          {decidable ? (
            <CardContent>
              <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
                <TextField
                  select
                  label="Outcome"
                  value={outcome}
                  sx={{ minWidth: 160 }}
                  onChange={(e) => {
                    setOutcome(e.target.value);
                  }}
                >
                  <MenuItem value="upheld">Upheld</MenuItem>
                  <MenuItem value="reversed">Reversed</MenuItem>
                  <MenuItem value="goodwill">Goodwill remedy</MenuItem>
                </TextField>
                <TextField
                  label="Rationale for the trader"
                  value={rationale}
                  multiline
                  sx={{ flex: 1 }}
                  onChange={(e) => {
                    setRationale(e.target.value);
                  }}
                />
                <Button
                  variant="contained"
                  disabled={busy || rationale.trim().length < 3}
                  onClick={() =>
                    void act(() => api.post(`/staff/tickets/${tkt}/decision`, { outcome, rationale: rationale.trim() }), "Decided; the trader is told.").then((ok) => {
                      if (ok) setRationale("");
                    })
                  }
                >
                  {t.dispute === "appealed" ? "Decide the appeal" : "Decide"}
                </Button>
              </Stack>
              <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                A reversal or a remedy is made afterwards through the approval flows (cases, corrections, coupons).
              </Typography>
            </CardContent>
          ) : null}
        </Card>
      ) : null}
      {t.status !== "closed" ? (
        <Card>
          <CardHeader title="Reply" subheader="The trader sees it from pipridge support and gets an email." />
          <CardContent>
            <Stack spacing={1.5}>
              <TextField
                label="Message"
                multiline
                minRows={3}
                value={reply}
                onChange={(e) => {
                  setReply(e.target.value);
                }}
              />
              <input
                type="file"
                aria-label="Attach files"
                multiple
                accept="image/png,image/jpeg,application/pdf"
                onChange={(e) => {
                  const chosen = Array.from(e.target.files ?? []);
                  setFiles(chosen.slice(0, 3));
                  setLeftOut(chosen.slice(3).map((f) => f.name));
                }}
              />
              <Typography variant="caption" color="text.secondary">
                {uploadHint(["image/png", "image/jpeg", "application/pdf"], MAX_FILE, 3)}
                {files.length > 0 ? ` Chosen: ${files.map((f) => `${f.name} (${sizeText(f.size)})`).join(", ")}.` : ""}
              </Typography>
              {leftOut.length > 0 ? (
                <Alert severity="warning">At most 3 files a message: {leftOut.join(", ")} not attached. Send them in another message.</Alert>
              ) : null}
              {tooBig ? <Alert severity="warning">Each file at most {sizeText(MAX_FILE)}.</Alert> : null}
              <div>
                <Button
                  variant="contained"
                  disabled={busy || reply.trim().length === 0 || tooBig}
                  onClick={() =>
                    void act(async () => {
                      const encoded = await Promise.all(files.map(encodeFile));
                      await api.post(`/staff/tickets/${tkt}/messages`, { body: reply.trim(), files: encoded });
                    }, "Sent.").then((ok) => {
                      if (ok) {
                        setReply("");
                        setFiles([]);
                        setLeftOut([]);
                      }
                    })
                  }
                >
                  Send
                </Button>
              </div>
            </Stack>
          </CardContent>
        </Card>
      ) : null}
    </>
  );
}
