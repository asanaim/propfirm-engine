import { Alert, Card, Chip, MenuItem, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography } from "@mui/material";
import { useState } from "react";
import { Title } from "react-admin";
import { Link } from "react-router-dom";
import { money, when } from "./format";
import { useGet } from "./useGet";

export interface AccountRow {
  acc: string;
  cif: string;
  ord: string;
  product_id: string;
  size_cents: number;
  stage: "s1" | "s2" | "funded";
  status: string;
  balance_cents: number | null;
  equity_cents: number | null;
  trading_days: number | null;
  created_at: number;
}

const STAGE: Record<string, string> = { s1: "Stage 1", s2: "Stage 2", funded: "Funded" };
const PRODUCT: Record<string, string> = { lite: "Lite", classic: "Classic", "one-step": "1-Step", instant: "Instant" };
const COLOUR: Record<string, "success" | "info" | "error" | "default" | "warning"> = {
  active: "success",
  passed: "info",
  breached: "error",
  voided: "error",
  expired: "default",
  pending: "warning",
};

/** The query for the chosen filters; empty ones are left out. */
export function accountQuery(stage: string, status: string, q: string): string {
  const p = new URLSearchParams();
  if (stage) p.set("stage", stage);
  if (status) p.set("status", status);
  const ref = q.trim().toUpperCase();
  if (/^[A-Z]{2,3}[0-9]{0,8}$/.test(ref)) p.set("q", ref);
  const text = p.toString();
  return `/staff/accounts${text ? `?${text}` : ""}`;
}

/** Trading accounts: every account with its owner, stage and live state,
filtered by stage, status and an ACC, CIF or ORD reference. The owner
opens in the trader's file. */
export function AccountsPage() {
  const [stage, setStage] = useState("");
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const { result } = useGet<{ total: number; capped: boolean; accounts: AccountRow[] }>(accountQuery(stage, status, q));
  return (
    <Stack spacing={2.5} sx={{ mt: 2, mb: 4 }}>
      <Title title="Trading accounts" />
      <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
        <TextField
          select
          label="Stage"
          value={stage}
          sx={{ minWidth: 140 }}
          onChange={(e) => {
            setStage(e.target.value);
          }}
        >
          <MenuItem value="">All</MenuItem>
          <MenuItem value="s1">Stage 1</MenuItem>
          <MenuItem value="s2">Stage 2</MenuItem>
          <MenuItem value="funded">Funded</MenuItem>
        </TextField>
        <TextField
          select
          label="Status"
          value={status}
          sx={{ minWidth: 140 }}
          onChange={(e) => {
            setStatus(e.target.value);
          }}
        >
          <MenuItem value="">All</MenuItem>
          {Object.keys(COLOUR).map((s) => (
            <MenuItem key={s} value={s}>
              {s}
            </MenuItem>
          ))}
        </TextField>
        <TextField
          label="ACC, CIF or ORD"
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
          }}
        />
      </Stack>
      {result.state === "loading" ? <Typography color="text.secondary">Loading…</Typography> : null}
      {result.state === "error" ? <Alert severity="error">{result.message}</Alert> : null}
      {result.state === "ready" ? (
        <Card>
          <Typography variant="body2" color="text.secondary" sx={{ px: 2, pt: 1.5 }}>
            {result.data.total} {result.data.total === 1 ? "account" : "accounts"}
            {result.data.capped ? " among the newest 2,000; narrow the filters to see older ones" : ""}
          </Typography>
          <Table size="small" aria-label="Trading accounts">
            <TableHead>
              <TableRow>
                <TableCell>Account</TableCell>
                <TableCell>Owner</TableCell>
                <TableCell>Product</TableCell>
                <TableCell>Status</TableCell>
                <TableCell align="right">Balance</TableCell>
                <TableCell align="right">Equity</TableCell>
                <TableCell align="right">Days</TableCell>
                <TableCell>Opened</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {result.data.accounts.map((a) => (
                <TableRow key={a.acc}>
                  <TableCell>{a.acc}</TableCell>
                  <TableCell>
                    <Link to={`/traders?cif=${a.cif}`}>{a.cif}</Link>
                  </TableCell>
                  <TableCell>
                    {`${PRODUCT[a.product_id] ?? a.product_id} $${Math.trunc(a.size_cents / 100).toLocaleString("en-US")}, ${STAGE[a.stage] ?? a.stage}`}
                  </TableCell>
                  <TableCell>
                    <Chip size="small" color={COLOUR[a.status] ?? "default"} label={a.status} />
                  </TableCell>
                  <TableCell align="right">{money(a.balance_cents)}</TableCell>
                  <TableCell align="right">{money(a.equity_cents)}</TableCell>
                  <TableCell align="right">{a.trading_days ?? "-"}</TableCell>
                  <TableCell>{when(a.created_at)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      ) : null}
    </Stack>
  );
}
