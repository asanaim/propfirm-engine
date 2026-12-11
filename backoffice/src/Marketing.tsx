import { FormDialog, ListActions, NoMatch, searchText, useSearch } from "./list";
import { StatusPill } from "./status";
import { Alert, Button, Card, CardContent, CardHeader, MenuItem, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography } from "@mui/material";
import { useState } from "react";
import { Title } from "react-admin";
import { ApiError } from "./api";
import { useBackOffice } from "./context";
import { when } from "./format";
import { useGet } from "./useGet";
import { useInFlight } from "./useInFlight";

type State = "proposed" | "approved" | "rejected" | "cancelled";

export interface MarketingMessage {
  id: number;
  title: string;
  body: string;
  link: string;
  created_by: string;
  created_at: number;
  state: State;
  decided_by: string | null;
  decided_at: number | null;
  reason: string | null;
  pushed: number;
  emailed: number;
}

export interface MarketingDesk {
  on: boolean;
  email: boolean;
  links: string[];
  messages: MarketingMessage[];
}

/** Where an approved message went, in words. */
export function reach(m: MarketingMessage, email: boolean): string {
  if (m.state !== "approved") return "";
  const parts = [`shown in the portal, pushed to ${String(m.pushed)} trader${m.pushed === 1 ? "" : "s"}`];
  if (email || m.emailed > 0) parts.push(`emailed to ${String(m.emailed)}`);
  return parts.join(", ");
}

const messageText = (m: MarketingMessage) => searchText(m.title, m.body, m.state, m.created_by);

/** Marketing messages (plan section 11, line 3; D-15.54): a title, a few
lines and a portal page. One person proposes, another approves; it is then
shown on the portal's home page and pushed to traders whose choice is on.
Marketing email stays off unless the policy's switch is turned on. */
export function MarketingPage() {
  const { result, reload } = useGet<MarketingDesk>("/staff/marketing");
  const { api } = useBackOffice();
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [link, setLink] = useState("/");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [adding, setAdding] = useState(false);
  const desk = result.state === "ready" ? result.data : null;
  const search = useSearch(desk?.messages ?? null, messageText);

  const { busy, once } = useInFlight();
  async function act(path: string, payload: unknown, done: string): Promise<boolean> {
    const sent = await once(async () => {
      setMessage(null);
      try {
        await api.post(path, payload);
        setMessage({ ok: true, text: done });
        reload();
        return true;
      } catch (exc) {
        setMessage({ ok: false, text: exc instanceof ApiError ? exc.message : "The request failed." });
        return false;
      }
    });
    return sent ?? false;
  }

  return (
    <Stack spacing={2.5} sx={{ mt: 2, mb: 4 }}>
      <Title title="Marketing messages" />
      {message && !adding ? <Alert severity={message.ok ? "success" : "error"}>{message.text}</Alert> : null}
      {desk && !desk.on ? <Alert severity="info">Marketing messages are switched off in the policy.</Alert> : null}
      {desk ? (
        <Typography color="text.secondary">
          {desk.email ? "Marketing email is on: traders who chose email also get each message by email." : "Marketing email is off: messages are shown in the portal and pushed, never emailed."} Only traders who turned them on, on their profile page, get them.
        </Typography>
      ) : null}
      <FormDialog open={adding} title="New marketing message" subheader="No prices, rewards or web addresses: pick the portal page it opens. A second person approves before traders see it." onClose={() => { setAdding(false); }}>
        {adding && message ? <Alert severity={message.ok ? "success" : "error"}>{message.text}</Alert> : null}
        <Stack spacing={2}>
          <TextField
            label="Title"
            value={title}
            slotProps={{ htmlInput: { maxLength: 80 } }}
            helperText={`${String(title.length)} of 80`}
            onChange={(e) => {
              setTitle(e.target.value);
            }}
          />
          <TextField
            label="Text"
            multiline
            minRows={4}
            value={body}
            slotProps={{ htmlInput: { maxLength: 600 } }}
            helperText={`${String(body.length)} of 600`}
            onChange={(e) => {
              setBody(e.target.value);
            }}
          />
          <TextField
            select
            label="Page it opens"
            value={link}
            onChange={(e) => {
              setLink(e.target.value);
            }}
          >
            {(desk?.links ?? ["/"]).map((l) => (
              <MenuItem key={l} value={l}>
                {l}
              </MenuItem>
            ))}
          </TextField>
          <div>
            <Button
              variant="contained"
              disabled={busy || title.trim().length < 3 || body.trim().length < 10 || body.includes("[[")}
              onClick={() => {
                void act("/staff/marketing", { title, body, link }, "Proposed: a second person approves it.").then((ok) => {
                  if (ok) {
                    setTitle("");
                    setBody("");
                    setLink("/");
                    setAdding(false);
                  }
                });
              }}
            >
              Propose
            </Button>
          </div>
        </Stack>
      </FormDialog>
      <Card>
        <CardHeader title="Messages" action={<ListActions label="messages" query={search.query} onQuery={search.setQuery} addLabel="New message" onAdd={() => { setAdding(true); }} />} />
        <CardContent>
          {result.state === "loading" ? <Typography color="text.secondary">Loading…</Typography> : null}
          {result.state === "error" ? <Alert severity="error">{result.message}</Alert> : null}
          {desk && desk.messages.length === 0 ? <Typography color="text.secondary">No message yet.</Typography> : null}
          {desk && desk.messages.length > 0 ? (
            <Table size="small" aria-label="Marketing messages">
              <TableHead>
                <TableRow>
                  <TableCell>Title</TableCell>
                  <TableCell>State</TableCell>
                  <TableCell>Proposed</TableCell>
                  <TableCell>Reach</TableCell>
                  <TableCell />
                </TableRow>
              </TableHead>
              <TableBody>
                {search.shown.map((m) => (
                  <TableRow key={m.id}>
                    <TableCell title={m.body}>
                      {m.title} <Typography component="span" variant="body2" color="text.secondary">{m.link}</Typography>
                    </TableCell>
                    <TableCell>
                      <StatusPill status={m.state} />
                    </TableCell>
                    <TableCell>
                      {m.created_by}, {when(m.created_at)}
                    </TableCell>
                    <TableCell>{m.state === "proposed" ? "" : m.state === "approved" ? reach(m, desk.email) : `by ${m.decided_by ?? ""}`}</TableCell>
                    <TableCell>
                      {m.state === "proposed" ? (
                        <Stack direction="row" spacing={1}>
                          <Button
                            disabled={busy}
                            size="small"
                            onClick={() => {
                              void act(`/staff/marketing/${String(m.id)}/decision`, { decision: "approve" }, "Approved: shown in the portal and pushed now.");
                            }}
                          >
                            Approve
                          </Button>
                          <Button
                            disabled={busy}
                            size="small"
                            color="error"
                            onClick={() => {
                              void act(`/staff/marketing/${String(m.id)}/decision`, { decision: "reject" }, "Rejected.");
                            }}
                          >
                            Reject
                          </Button>
                          <Button
                            disabled={busy}
                            size="small"
                            color="inherit"
                            onClick={() => {
                              void act(`/staff/marketing/${String(m.id)}/decision`, { decision: "cancel" }, "Cancelled.");
                            }}
                          >
                            Cancel
                          </Button>
                        </Stack>
                      ) : null}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : null}
          <NoMatch query={search.query} shown={search.shown.length} total={desk ? desk.messages.length : 0} />
        </CardContent>
      </Card>
    </Stack>
  );
}
