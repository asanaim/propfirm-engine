import { Alert, Button, Card, CardContent, CardHeader, Chip, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField, Typography } from "@mui/material";
import { useState } from "react";
import { ApiError } from "./api";
import { useBackOffice } from "./context";
import { usd } from "./Scaling";
import { useGet } from "./useGet";
import { useInFlight } from "./useInFlight";

/** Where a partner's commission switch stands (D-15.62). */
export interface StopView {
  stopped: boolean;
  since: number | null;
  stopped_by: string | null;
  reason: string | null;
  asked_by: string | null;
  ask_reason: string | null;
}

/** One partner's line of the quality report (D-15.62), all time. */
export interface QualityRow {
  cif: string;
  name: string;
  code: string | null;
  referred: number;
  buyers: number;
  orders: number;
  sales_cents: number;
  refunds: number;
  refunded_cents: number;
  chargebacks: number;
  chargeback_cents: number;
  chargebacks_lost: number;
  lost_cents: number;
  detector_hits: number;
  payouts: number;
  payouts_cents: number;
  net_sales_cents: number;
  payout_ratio_bp: number | null;
  earned_cents: number;
  taken_back_cents: number;
  cohort_alarm: boolean;
  stop: StopView;
}

/** A ratio in basis points as a percent with two decimals, as the engine
gave it (already rounded down); a dash with no net sales. */
export function ratioText(bp: number | null): string {
  if (bp === null) return "–";
  return `${String(Math.trunc(bp / 100))}.${String(bp % 100).padStart(2, "0")} %`;
}

/** What the switch button does next for this partner. */
export function switchAction(stop: StopView): { label: string; path: "stop" | "resume" } {
  if (!stop.stopped) return { label: "Stop commission", path: "stop" };
  return stop.asked_by === null ? { label: "Ask to resume", path: "resume" } : { label: "Confirm resume", path: "resume" };
}

/** The partner quality report and the switch that stops a partner's
commission (build plan section 11, line 6; D-15.62). One person stops it;
two resume it (one asks, another confirms). */
export function PartnerQuality() {
  const { api } = useBackOffice();
  const { result, reload } = useGet<{ rows?: QualityRow[] }>("/staff/partners/quality");
  const rows = result.state === "ready" ? (result.data.rows ?? []) : [];
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const { busy, once } = useInFlight();

  const act = async (row: QualityRow) => {
    const { path } = switchAction(row.stop);
    await once(async () => {
      setMessage(null);
      try {
        const got = await api.post<StopView>(`/staff/partners/${row.cif}/${path}`, { reason: reason.trim() });
        const text = got.stopped
          ? got.asked_by === null
            ? `Commission of ${row.cif} stopped.`
            : `Resuming ${row.cif} asked; a second person confirms it.`
          : `Commission of ${row.cif} resumed.`;
        setMessage({ ok: true, text });
        setReason("");
        reload();
      } catch (exc) {
        setMessage({ ok: false, text: exc instanceof ApiError ? exc.message : "The request failed." });
      }
    });
  };

  return (
    <Card>
      <CardHeader
        title="Partner quality"
        subheader="Per partner, all time: what their referred traders bought, refunds, chargebacks, detector hits and payouts. Payout ratio is payouts over net sales (sales less refunds and chargebacks lost). One person stops a partner's commission; two resume it."
      />
      <CardContent>
        {message ? (
          <Alert severity={message.ok ? "success" : "error"} sx={{ mb: 1.5 }}>
            {message.text}
          </Alert>
        ) : null}
        {result.state === "loading" ? <Typography color="text.secondary">Loading…</Typography> : null}
        {result.state === "error" ? <Alert severity="error">The partner report could not be read.</Alert> : null}
        {result.state === "ready" && rows.length === 0 ? <Typography color="text.secondary">No partner has referred anyone yet.</Typography> : null}
        {result.state === "ready" && rows.length > 0 ? (
          <>
            <TextField
              label="Reason to stop or resume"
              value={reason}
              onChange={(e) => {
                setReason(e.target.value);
              }}
              size="small"
              fullWidth
              sx={{ mb: 1.5 }}
            />
            <Table size="small" aria-label="Partner quality">
              <TableHead>
                <TableRow>
                  <TableCell>Partner</TableCell>
                  <TableCell align="right">Referred / bought</TableCell>
                  <TableCell align="right">Sales</TableCell>
                  <TableCell align="right">Refunds</TableCell>
                  <TableCell align="right">Chargebacks (lost)</TableCell>
                  <TableCell align="right">Detector hits</TableCell>
                  <TableCell align="right">Payouts</TableCell>
                  <TableCell align="right">Payout ratio</TableCell>
                  <TableCell align="right">Commission (taken back)</TableCell>
                  <TableCell>Commission</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {rows.map((r) => {
                  const next = switchAction(r.stop);
                  return (
                    <TableRow key={r.cif}>
                      <TableCell>
                        <Typography variant="body2">{r.name}</Typography>
                        <Typography variant="caption" color="text.secondary" sx={{ fontFamily: "monospace" }}>
                          {r.cif} {r.code ?? ""}
                        </Typography>
                      </TableCell>
                      <TableCell align="right">
                        {r.referred} / {r.buyers}
                      </TableCell>
                      <TableCell align="right">{usd(r.sales_cents)}</TableCell>
                      <TableCell align="right">
                        {r.refunds} · {usd(r.refunded_cents)}
                      </TableCell>
                      <TableCell align="right">
                        {r.chargebacks} ({r.chargebacks_lost}) · {usd(r.chargeback_cents)}
                      </TableCell>
                      <TableCell align="right">{r.detector_hits}</TableCell>
                      <TableCell align="right">
                        {r.payouts} · {usd(r.payouts_cents)}
                      </TableCell>
                      <TableCell align="right">{ratioText(r.payout_ratio_bp)}</TableCell>
                      <TableCell align="right">
                        {usd(r.earned_cents)} ({usd(r.taken_back_cents)})
                      </TableCell>
                      <TableCell>
                        <Stack spacing={0.5} sx={{ alignItems: "flex-start" }}>
                          {r.cohort_alarm ? <Chip size="small" color="warning" label="Cohort alarm" /> : null}
                          {r.stop.stopped ? (
                            <Typography variant="body2" color="error">
                              Stopped by {r.stop.stopped_by ?? ""}: {r.stop.reason ?? ""}
                            </Typography>
                          ) : null}
                          {r.stop.asked_by !== null ? (
                            <Typography variant="body2" color="text.secondary">
                              Resume asked by {r.stop.asked_by}: {r.stop.ask_reason ?? ""}
                            </Typography>
                          ) : null}
                          <Button
                            size="small"
                            variant="outlined"
                            color={next.path === "stop" ? "error" : "primary"}
                            disabled={busy || reason.trim().length < 3}
                            onClick={() => {
                              void act(r);
                            }}
                          >
                            {next.label}
                          </Button>
                        </Stack>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}
