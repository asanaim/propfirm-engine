import { Alert, Button, Card, CardContent, CardHeader, Chip, MenuItem, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography } from "@mui/material";
import { useState } from "react";
import { Title, usePermissions } from "react-admin";
import { ApiError } from "./api";
import { useBackOffice } from "./context";
import { useGet } from "./useGet";

export interface SymbolState {
  active: string;
  halted: boolean;
  /** provider: ms UTC of its last price */
  seen: Record<string, number>;
}

export interface FeedEventRow {
  symbol: string;
  kind: string;
  active: string;
  detail: string;
  ts: number;
}

export interface FeedsView {
  providers: string[];
  main: string;
  backup: string;
  limits: { failover_ms: number; recover_ms: number; divergence_bp: number; divergence_updates: number };
  /** null: the router is not running (prices go straight to the engine) */
  router: { main: string; backup: string; at: number; symbols: Record<string, SymbolState> } | null;
  events: FeedEventRow[];
}

const NAMES: Record<string, string> = { twelve_data: "Twelve Data", oanda: "OANDA", none: "None" };

export function providerName(p: string): string {
  return NAMES[p] ?? p;
}

/** Provider ids in an event's detail, as staff read them. */
export function named(detail: string): string {
  return detail.replace(/\b(twelve_data|oanda)\b/g, (id) => providerName(id));
}

/** Seconds since a provider last priced a symbol, as shown. */
export function ago(at: number | undefined, now: number): string {
  if (at === undefined) return "never";
  const s = Math.max(0, Math.round((now - at) / 1000));
  return s < 120 ? `${String(s)} s ago` : `${String(Math.round(s / 60))} min ago`;
}

/** The symbols that need a look first: halted, then on the backup. */
export function attention(symbols: Record<string, SymbolState>, main: string): [string, SymbolState][] {
  const rank = (s: SymbolState) => (s.halted ? 0 : s.active !== main ? 1 : 2);
  return Object.entries(symbols).sort(([a, x], [b, y]) => rank(x) - rank(y) || a.localeCompare(b));
}

const utc = (ms: number) => new Date(ms).toISOString().slice(0, 19).replace("T", " ");

/** Price feeds (rule AC24, D-15.15): the main and backup providers, each
symbol's active provider, and the failovers and halts. Choosing providers
is a proposal a second admin or owner approves. */
export function PriceFeedsPage() {
  const { result, reload } = useGet<FeedsView>("/admin/price-feeds");
  const { permissions } = usePermissions<string[]>();
  const canChange = Array.isArray(permissions) && permissions.includes("settings.change");
  return (
    <Stack spacing={2.5} sx={{ mt: 2, mb: 4 }}>
      <Title title="Price feeds" />
      <Typography color="text.secondary">
        The main provider prices every symbol. When it sends nothing for a symbol while the backup still does, that symbol moves to the backup and the risk desk is notified; it moves back once the main is steady. When both send and disagree, the symbol is halted: no price reaches the engine until they agree.
      </Typography>
      {result.state === "loading" ? <Typography color="text.secondary">Loading…</Typography> : null}
      {result.state === "error" ? <Alert severity="error">{result.message}</Alert> : null}
      {result.state === "ready" ? (
        <>
          <Providers view={result.data} canChange={canChange} done={reload} />
          <Symbols view={result.data} />
          <Events view={result.data} />
        </>
      ) : null}
    </Stack>
  );
}

function Providers({ view, canChange, done }: { view: FeedsView; canChange: boolean; done: () => void }) {
  const { api } = useBackOffice();
  const [main, setMain] = useState(view.main);
  const [backup, setBackup] = useState(view.backup);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const changed = main !== view.main || backup !== view.backup;
  const same = main === backup;
  const propose = async () => {
    setBusy(true);
    setMessage(null);
    try {
      await api.put("/admin/price-feeds", { main, backup, reason: reason.trim() });
      setMessage({ ok: true, text: "Proposed. A second admin or owner approves it under Setting proposals." });
      done();
    } catch (exc) {
      setMessage({ ok: false, text: exc instanceof ApiError ? exc.message : "The proposal failed." });
    } finally {
      setBusy(false);
    }
  };
  const l = view.limits;
  return (
    <Card>
      <CardHeader slotProps={{ title: { component: "h2" } }} title="Providers" subheader={`Failover after ${String(l.failover_ms / 1000)} s of silence; back after ${String(l.recover_ms / 1000)} s steady; halt beyond ${String(l.divergence_bp)} bp for ${String(l.divergence_updates)} prices. Limits are in the policy file, [feeds].`} />
      <CardContent sx={{ pt: 0 }}>
        <Stack spacing={2}>
          {view.router === null ? <Alert severity="info">The price router is not running: prices go straight from the main provider to the engine, with no failover.</Alert> : null}
          <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
            <TextField select label="Main" value={main} disabled={!canChange} onChange={(e) => { setMain(e.target.value); }} sx={{ minWidth: 200 }}>
              {view.providers.map((p) => <MenuItem key={p} value={p}>{providerName(p)}</MenuItem>)}
            </TextField>
            <TextField select label="Backup" value={backup} disabled={!canChange} onChange={(e) => { setBackup(e.target.value); }} sx={{ minWidth: 200 }}>
              {[...view.providers, "none"].map((p) => <MenuItem key={p} value={p}>{providerName(p)}</MenuItem>)}
            </TextField>
          </Stack>
          {same ? <Alert severity="warning">The backup must be another provider than the main.</Alert> : null}
          {canChange ? (
            <>
              <TextField label="Reason (kept with the record)" value={reason} onChange={(e) => { setReason(e.target.value); }} slotProps={{ htmlInput: { maxLength: 500 } }} />
              {message === null ? null : <Alert severity={message.ok ? "success" : "error"}>{message.text}</Alert>}
              <div>
                <Button variant="contained" disabled={busy || !changed || same || reason.trim() === ""} onClick={() => { void propose(); }}>
                  Propose providers
                </Button>
              </div>
            </>
          ) : null}
        </Stack>
      </CardContent>
    </Card>
  );
}

function Symbols({ view }: { view: FeedsView }) {
  if (view.router === null) return null;
  const rows = attention(view.router.symbols, view.router.main);
  const now = view.router.at;
  const providers = [view.router.main, ...(view.router.backup === "none" ? [] : [view.router.backup])];
  return (
    <Card>
      <CardHeader slotProps={{ title: { component: "h2" } }} title="Symbols" subheader={`As of ${utc(now)} UTC`} />
      <CardContent sx={{ pt: 0 }}>
        <Table size="small" aria-label="Symbols">
          <TableHead>
            <TableRow>
              <TableCell>Symbol</TableCell>
              <TableCell>State</TableCell>
              {providers.map((p) => <TableCell key={p}>{providerName(p)}: last update</TableCell>)}
            </TableRow>
          </TableHead>
          <TableBody>
            {rows.map(([name, s]) => (
              <TableRow key={name}>
                <TableCell>{name}</TableCell>
                <TableCell>
                  {s.halted ? <Chip size="small" color="error" label="Halted" /> : s.active === view.router?.main ? <Chip size="small" color="success" label={`On ${providerName(s.active)}`} /> : <Chip size="small" color="warning" label={`On backup ${providerName(s.active)}`} />}
                </TableCell>
                {providers.map((p) => <TableCell key={p}>{ago(s.seen[p], now)}</TableCell>)}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

const KINDS: Record<string, string> = { failover: "Failover", restored: "Restored", halted: "Halted", resumed: "Resumed", switched: "Providers changed" };

function Events({ view }: { view: FeedsView }) {
  return (
    <Card>
      <CardHeader slotProps={{ title: { component: "h2" } }} title="Latest events" />
      <CardContent sx={{ pt: 0 }}>
        {view.events.length === 0 ? (
          <Typography color="text.secondary">No failover or halt yet.</Typography>
        ) : (
          <Table size="small" aria-label="Latest events">
            <TableHead>
              <TableRow>
                <TableCell>When (UTC)</TableCell>
                <TableCell>Symbol</TableCell>
                <TableCell>Event</TableCell>
                <TableCell>Active</TableCell>
                <TableCell>Detail</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {view.events.map((e, i) => (
                <TableRow key={`${String(e.ts)}:${e.symbol}:${String(i)}`}>
                  <TableCell>{utc(e.ts)}</TableCell>
                  <TableCell>{e.symbol === "*" ? "All" : e.symbol}</TableCell>
                  <TableCell>{KINDS[e.kind] ?? e.kind}</TableCell>
                  <TableCell>{providerName(e.active)}</TableCell>
                  <TableCell>{named(e.detail)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}
