import { Stack } from "@mui/material";
import {
  Datagrid,
  FunctionField,
  List,
  SelectInput,
  Show,
  SimpleShowLayout,
  TextField,
  useRecordContext,
  type RaRecord,
} from "react-admin";
import { ActionButton } from "../ActionButton";
import { ClassControl } from "../ClassControl";
import { MoneyField, TimeField } from "../fields";
import { History } from "./History";

/** Why a payout is denied (D-15.47): the monthly transparency report on the
public proof page counts these; the written reason goes to the trader only. */
export const DENIAL_GROUNDS = [
  { id: "trading_rules", name: "A trading rule or payout condition was not met" },
  { id: "prohibited_strategy", name: "A forbidden practice (hedging across accounts, copy trading)" },
  { id: "identity", name: "Identity or account ownership not confirmed" },
  { id: "payout_destination", name: "The wallet or payout method could not be used" },
  { id: "other", name: "Other" },
];

const STATUSES = ["requested", "approved", "debited", "sent", "paid", "denied", "cancelled", "failed"];
const choices = (xs: string[]) => xs.map((x) => ({ id: x, name: x }));

const filters = [<SelectInput key="status" source="status" choices={choices(STATUSES)} alwaysOn />];

export function PayoutList() {
  return (
    <List filters={filters} filterDefaultValues={{ status: "requested" }} sort={{ field: "requested_at", order: "ASC" }}>
      <Datagrid rowClick="show" bulkActionButtons={false}>
        <TextField source="po" />
        <TextField source="acc" />
        <TextField source="cif" />
        <MoneyField source="trader_amount_cents" label="To the trader" />
        <TextField source="status" />
        <FunctionField label="Approvals" render={(r: RaRecord) => approvalCount(r)} />
        <TimeField source="requested_at" label="Requested" />
      </Datagrid>
    </List>
  );
}

/** The API's `approvals` is a count (the list and the record alike). */
export function approvalCount(r: RaRecord): number {
  return typeof r.approvals === "number" ? r.approvals : 0;
}

/** Who approved, in order: the record's history ("approved" steps, each
with `by`). Only the single record has a history. */
export function approvers(r: RaRecord): string[] {
  const history = Array.isArray(r.history) ? (r.history as { kind?: unknown; detail?: { by?: unknown } }[]) : [];
  return history.filter((e) => e.kind === "approved" && typeof e.detail?.by === "string").map((e) => String(e.detail?.by));
}

/** Pass (T2+, payouts), then authorise (an admin, another person): the API
decides which step is due; this button sends "approve". */
function PayoutActions() {
  const record = useRecordContext();
  if (record?.status !== "requested") return null;
  const po = String(record.po);
  return (
    <Stack direction="row" spacing={1}>
      <ActionButton label="Approve (pass or authorise)" path={`/staff/payouts/${po}/approve`} />
      <ActionButton
        label="Deny"
        color="error"
        path={`/staff/payouts/${po}/deny`}
        fieldLabel="Reason (the trader reads it)"
        choice={{ field: "ground", label: "Ground (counted in the public monthly report)", options: DENIAL_GROUNDS }}
      />
    </Stack>
  );
}

interface ShortHoldView {
  seconds: number;
  trades: number;
  short_trades: number;
  profit_cents: number;
  short_profit_cents: number;
  share_basis_points: number;
}

/** The period's short holds in words: "62.5% of profit (3 of 40 trades)
closed by the trader within 60 s". */
export function shortHoldText(v: ShortHoldView | null | undefined): string {
  if (v === null || v === undefined) return "-";
  if (v.profit_cents <= 0) return `No profit this period (${v.trades.toString()} trades)`;
  const pct = `${Math.floor(v.share_basis_points / 100).toString()}.${(v.share_basis_points % 100).toString().padStart(2, "0")}%`;
  return `${pct} of profit from ${v.short_trades.toString()} of ${v.trades.toString()} trades closed by the trader within ${v.seconds.toString()} s`;
}

export function PayoutShow() {
  return (
    <Show>
      <SimpleShowLayout>
        <PayoutActions />
        <TextField source="po" />
        <TextField source="acc" />
        <TextField source="cif" />
        <TextField source="status" />
        <MoneyField source="trader_amount_cents" label="To the trader" />
        <MoneyField source="debit_cents" label="Debited from the account" />
        <FunctionField label="Approved by" render={(r: RaRecord) => approvers(r).join(", ") || "-"} />
        <ClassControl />
        <FunctionField label="Short holds this period" render={(r: RaRecord) => shortHoldText(r.short_hold as ShortHoldView | null | undefined)} />
        <FunctionField
          label="Wallet"
          render={(r: RaRecord) => {
            const w = r.wallet as { network?: string; address?: string } | undefined;
            return w === undefined ? "-" : `${w.network ?? ""} ${w.address ?? ""}`;
          }}
        />
        <TimeField source="requested_at" label="Requested" />
        <TimeField source="paid_at" label="Paid" />
        <TextField source="provider_ref" emptyText="-" />
        <TextField source="failure" emptyText="-" />
        <History />
      </SimpleShowLayout>
    </Show>
  );
}
