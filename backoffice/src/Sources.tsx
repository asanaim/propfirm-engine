import { Alert, Box, Card, CardContent, CardHeader, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography } from "@mui/material";
import { useState } from "react";
import { usd } from "./Scaling";
import { useGet } from "./useGet";

/** One line of the sales by source report (D-15.52). */
export interface SourceRow {
  channel: string;
  partner: string | null;
  source: string | null;
  campaign: string | null;
  placed: number;
  paid: number;
  paid_cents: number;
}

const CHANNELS: Record<string, string> = {
  partner: "Partner",
  paid: "Paid ads",
  email: "Email",
  social: "Social",
  search: "Search",
  other: "Other link",
  direct: "Direct",
  unrecorded: "Not recorded",
};

export function channelLabel(channel: string): string {
  return CHANNELS[channel] ?? channel;
}

/** Orders paid out of orders placed, as a whole percent; a dash with none placed. */
export function paidShare(row: Pick<SourceRow, "placed" | "paid">): string {
  return row.placed === 0 ? "–" : `${Math.round((100 * row.paid) / row.placed)} %`;
}

/** Channel totals, most paid first. */
export function byChannel(rows: SourceRow[]): SourceRow[] {
  const totals = new Map<string, SourceRow>();
  for (const r of rows) {
    const t = totals.get(r.channel) ?? { channel: r.channel, partner: null, source: null, campaign: null, placed: 0, paid: 0, paid_cents: 0 };
    totals.set(r.channel, { ...t, placed: t.placed + r.placed, paid: t.paid + r.paid, paid_cents: t.paid_cents + r.paid_cents });
  }
  return [...totals.values()].sort((a, b) => b.paid_cents - a.paid_cents || b.paid - a.paid || a.channel.localeCompare(b.channel));
}

function Lines({ rows, detail }: { rows: SourceRow[]; detail: boolean }) {
  return (
    <Table size="small">
      <TableHead>
        <TableRow>
          <TableCell>Channel</TableCell>
          {detail ? (
            <>
              <TableCell>Partner code</TableCell>
              <TableCell>Source</TableCell>
              <TableCell>Campaign</TableCell>
            </>
          ) : null}
          <TableCell align="right">Placed</TableCell>
          <TableCell align="right">Paid</TableCell>
          <TableCell align="right">Paid share</TableCell>
          <TableCell align="right">Paid amount</TableCell>
        </TableRow>
      </TableHead>
      <TableBody>
        {rows.map((r) => (
          <TableRow key={[r.channel, r.partner, r.source, r.campaign].join("|")}>
            <TableCell>{channelLabel(r.channel)}</TableCell>
            {detail ? (
              <>
                <TableCell>{r.partner ?? "–"}</TableCell>
                <TableCell>{r.source ?? "–"}</TableCell>
                <TableCell>{r.campaign ?? "–"}</TableCell>
              </>
            ) : null}
            <TableCell align="right" sx={{ fontVariantNumeric: "tabular-nums" }}>{r.placed}</TableCell>
            <TableCell align="right" sx={{ fontVariantNumeric: "tabular-nums" }}>{r.paid}</TableCell>
            <TableCell align="right" sx={{ fontVariantNumeric: "tabular-nums" }}>{paidShare(r)}</TableCell>
            <TableCell align="right" sx={{ fontVariantNumeric: "tabular-nums" }}>{usd(r.paid_cents)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

/** Sales by source (plan section 11, line 1; D-15.52): orders placed in
the chosen UTC months by where they came from, free trials left out. */
export function SalesBySource() {
  const [range, setRange] = useState(() => {
    const now = new Date().toISOString().slice(0, 7); // the UTC month
    return { from: now, to: now }; // this month
  });
  const { result } = useGet<{ rows: SourceRow[] }>(`/staff/books/sales-by-source?from=${range.from}&to=${range.to}`);
  const rows = result.state === "ready" ? result.data.rows : [];
  return (
    <Card>
      <CardHeader title="Sales by source" subheader="Orders placed in these months (UTC) by where the visit came from. A referred customer's orders are the partner's. Free trials left out." />
      <CardContent>
        <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5} sx={{ mb: 2 }}>
          <TextField label="From" type="month" size="small" value={range.from} onChange={(e) => { setRange({ ...range, from: e.target.value }); }} slotProps={{ inputLabel: { shrink: true } }} />
          <TextField label="To" type="month" size="small" value={range.to} onChange={(e) => { setRange({ ...range, to: e.target.value }); }} slotProps={{ inputLabel: { shrink: true } }} />
        </Stack>
        {result.state === "loading" ? <Typography color="text.secondary">Loading…</Typography> : null}
        {result.state === "error" ? <Alert severity="error">The report could not be read.</Alert> : null}
        {result.state === "ready" && rows.length === 0 ? <Typography color="text.secondary">No orders in these months.</Typography> : null}
        {rows.length > 0 ? (
          <Stack spacing={2}>
            <Box sx={{ overflowX: "auto" }}>
              <Lines rows={byChannel(rows)} detail={false} />
            </Box>
            <Typography variant="subtitle2">By partner, source and campaign</Typography>
            <Box sx={{ overflowX: "auto" }}>
              <Lines rows={rows} detail />
            </Box>
          </Stack>
        ) : null}
      </CardContent>
    </Card>
  );
}
