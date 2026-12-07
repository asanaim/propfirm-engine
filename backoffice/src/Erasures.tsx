import { FormDialog, ListActions, NoMatch, searchText, useSearch } from "./list";
import { StatusPill } from "./status";
import { Alert, Button, Card, CardContent, CardHeader, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography } from "@mui/material";
import { useState } from "react";
import { Title } from "react-admin";
import { ApiError } from "./api";
import { useBackOffice } from "./context";
import { when } from "./format";
import { useGet } from "./useGet";
import { useInFlight } from "./useInFlight";

export interface ErasureRow {
  id: number;
  cif: string;
  reason: string;
  proposed_by: string;
  proposed_at: number;
  status: "proposed" | "approved" | "rejected" | "cancelled";
  decided_by: string | null;
  decided_at: number | null;
  decision_reason: string | null;
  erased: Record<string, number> | null;
}

/** The rows overwritten, in words; the identity login is removed by hand. */
export function summary(erased: Record<string, number>): string {
  const touched = Object.entries(erased)
    .filter(([k, n]) => k !== "identity_login" && n > 0)
    .map(([k, n]) => `${k.replace(/_/g, " ")} ${String(n)}`);
  return `${touched.join(", ") || "nothing"}. Remove the login in the identity provider by hand.`;
}

/** Data erasure (rule AC27, D-15.5): an owner proposes erasing a customer's
personal data, the other owner approves, and it runs at once. Refused while
the data must be kept: five years after the relationship ends, open money,
an open case. Records stay; only personal data is overwritten. */
const erasureText = (r: ErasureRow) => searchText(r.id, r.cif, r.status, r.proposed_by, r.reason);

export function ErasuresPage() {
  const { api } = useBackOffice();
  const { result, reload } = useGet<ErasureRow[]>("/admin/erasures");
  const [cif, setCif] = useState("");
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const [adding, setAdding] = useState(false);
  const search = useSearch(result.state === "ready" ? result.data : null, erasureText);

  const { busy, once } = useInFlight();
  async function send(path: string, body: unknown, done: string): Promise<boolean> {
    const sent = await once(async () => {
      setMessage(null);
      try {
        await api.post(path, body);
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

  async function decide(row: ErasureRow, decision: "approve" | "reject" | "cancel") {
    const why = window.prompt(`Reason to ${decision} erasure ${String(row.id)} of ${row.cif}`);
    if (why === null || why.trim().length < 3) return;
    await send(`/admin/erasures/${String(row.id)}/decision`, { decision, reason: why.trim() }, `Erasure ${String(row.id)}: ${decision}d.`);
  }

  return (
    <Stack spacing={2.5} sx={{ mt: 2, mb: 4 }}>
      <Title title="Data erasure" />
      {message && !adding ? <Alert severity={message.ok ? "success" : "error"}>{message.text}</Alert> : null}
      <FormDialog open={adding} title="Propose an erasure" subheader="Owners only. The other owner approves; the erasure runs at approval and cannot be undone." onClose={() => { setAdding(false); }}>
        {adding && message ? <Alert severity={message.ok ? "success" : "error"}>{message.text}</Alert> : null}
        <TextField
          label="Customer (CIF)"
          value={cif}
          onChange={(e) => {
            setCif(e.target.value.trim().toUpperCase());
          }}
        />
        <TextField
          label="Reason"
          value={reason}
          onChange={(e) => {
            setReason(e.target.value);
          }}
        />
        <div>
          <Button
            variant="contained"
            disabled={!/^CIF[0-9]{8}$/.test(cif) || reason.trim().length < 3}
            onClick={() => {
              void send("/admin/erasures", { cif, reason: reason.trim() }, "Proposed: the other owner decides it.").then((ok) => {
                if (!ok) return;
                setReason("");
                setAdding(false);
              });
            }}
          >
            Propose
          </Button>
        </div>
      </FormDialog>
      <Card>
        <CardHeader title="Erasures" action={<ListActions label="erasures" query={search.query} onQuery={search.setQuery} addLabel="Propose an erasure" onAdd={() => { setAdding(true); }} />} />
        <CardContent sx={{ pt: 0 }}>
          {result.state === "loading" ? <Typography color="text.secondary">Loading…</Typography> : null}
          {result.state === "error" ? <Alert severity="error">{result.message}</Alert> : null}
          {result.state === "ready" ? (
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell>No.</TableCell>
                <TableCell>Customer</TableCell>
                <TableCell>Proposed</TableCell>
                <TableCell>Status</TableCell>
                <TableCell>Outcome</TableCell>
                <TableCell />
              </TableRow>
            </TableHead>
            <TableBody>
              {search.shown.map((row) => (
                <TableRow key={row.id}>
                  <TableCell>{row.id}</TableCell>
                  <TableCell>{row.cif}</TableCell>
                  <TableCell>
                    {when(row.proposed_at)} by {row.proposed_by}: {row.reason}
                  </TableCell>
                  <TableCell>
                    <StatusPill status={row.status} />
                  </TableCell>
                  <TableCell>{row.erased ? summary(row.erased) : (row.decision_reason ?? "")}</TableCell>
                  <TableCell>
                    {row.status === "proposed" ? (
                      <Stack direction="row" spacing={1}>
                        <Button size="small" color="error" disabled={busy} onClick={() => void decide(row, "approve")}>
                          Approve and erase
                        </Button>
                        <Button size="small" disabled={busy} onClick={() => void decide(row, "reject")}>
                          Reject
                        </Button>
                        <Button size="small" color="inherit" disabled={busy} onClick={() => void decide(row, "cancel")}>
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
          <NoMatch query={search.query} shown={search.shown.length} total={result.state === "ready" ? result.data.length : 0} />
        </CardContent>
      </Card>
    </Stack>
  );
}
