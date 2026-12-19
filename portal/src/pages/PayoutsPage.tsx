import { useEffect, useState, type SyntheticEvent } from "react";
import { useApi, useMe } from "../api/ApiProvider";
import { payoutDelayText, useSiteStatus } from "../components/SiteStatus";
import type { PayMethod } from "./ShopPage";
import { ApiError } from "../api/client";
import type { AccountRecord, Eligibility, Payout, PayoutStatus, Wallet } from "../api/types";
import { useAuth } from "../auth/AuthProvider";
import { Problem } from "../components/Problem";
import { Button, Card, Loading, Notice } from "../components/ui";
import { formatCents, formatDate, formatDateTime, formatSize } from "../lib/money";
import { Link } from "../router";
import { useT } from "../components/Language";
import { tk } from "../lib/i18n";

/** Payouts (screens 4d): the payout wallet (USDT, TRC-20) and, for each
funded account, what is payable now, the request, and the payouts made. */

export const PAYOUT_TEXT: Record<PayoutStatus, string> = {
  requested: tk("Being approved"),
  approved: tk("Approved"),
  debited: tk("Taken from the account"),
  sent: tk("Sent"),
  paid: tk("Paid"),
  denied: tk("Denied"),
  cancelled: tk("Cancelled"),
  failed: tk("Failed"),
};

const CHECK_TEXT: Record<string, string> = {
  pass: tk("Met"),
  fail: tk("Not met"),
  not_decided_here: tk("Checked on request"),
};

/** A TRON address shape (the API checks its Base58Check checksum). */
export function looksLikeTron(address: string): boolean {
  return /^T[1-9A-HJ-NP-Za-km-z]{33}$/.test(address);
}

export function PayoutsPage() {
  const t = useT();
  const auth = useAuth();
  const me = useMe();
  const site = useSiteStatus();
  const [round, setRound] = useState(0);
  if (me.status === "loading") return <Loading />;
  if (me.status === "anonymous") {
    return (
      <div className="page">
        <h1>{t("Payouts")}</h1>
        <Button onClick={() => void auth.signIn("/payouts")}>{t("Sign in to see your payouts")}</Button>
      </div>
    );
  }
  if (me.status === "unregistered") {
    return (
      <div className="page">
        <h1>{t("Payouts")}</h1>
        <Notice>{t("Create your trader profile first on the {link}.", { link: <Link href="/">{t("overview")}</Link> })}</Notice>
      </div>
    );
  }
  if (me.status === "error") return <Notice tone="error">{t(me.error)}</Notice>;
  const funded = me.me.accounts.filter((a) => a.stage === "funded");
  const walletSaved = () => {
    setRound((r) => r + 1);
  };
  return (
    <div className="page">
      <h1>{t("Payouts")}</h1>
      {site.status.payouts_delayed ? <Notice>{payoutDelayText(site.status.payouts_delayed_since, t)}</Notice> : null}
      <WalletCard onSaved={walletSaved} />
      {funded.length === 0 ? (
        <Card>
          <p>{t("Payouts are made from funded accounts. See {link} for your onboarding.", { link: <Link href="/funded">{t("Funded")}</Link> })}</p>
        </Card>
      ) : (
        funded.map((a) => <AccountPayouts key={`${a.acc}-${String(round)}`} account={a} onChange={walletSaved} />)
      )}
      <PayoutHistory key={round} onChange={walletSaved} />
    </div>
  );
}

/** A network a payout wallet may be on now (D-14.26). */
export interface PayoutNetwork {
  code: string;
  name: string;
  currency: string;
  hint: string;
}

const TRON: PayoutNetwork = { code: "TRC20", name: "USDT on TRON (TRC-20)", currency: "USDT", hint: "starts with T, 34 characters" };
const NETWORK_NAMES: Record<string, string> = {
  TRC20: "USDT on TRON (TRC-20)",
  ERC20: "USDT on Ethereum (ERC-20)",
  BEP20: "USDT on BNB Smart Chain (BEP-20)",
  POLYGON: "USDT on Polygon",
};

/** The shape of an address on a network; the server checks it fully
(Base58Check on TRON, the EIP-55 checksum on the others). */
export function looksLike(network: string, address: string): boolean {
  return network === "TRC20" ? looksLikeTron(address) : /^0x[0-9a-fA-F]{40}$/.test(address);
}

/** The payout wallet: shown on the Payouts page and in the profile
(plan section 9, part A, line 10; D-15.76). */
export function WalletCard({ onSaved }: { onSaved?: () => void }) {
  const t = useT();
  const api = useApi();
  const [networks, setNetworks] = useState<PayoutNetwork[]>([]);
  const [chosenNetwork, setChosenNetwork] = useState<string | null>(null);
  const [wallet, setWallet] = useState<Wallet | null | undefined>(undefined);
  const [error, setError] = useState<unknown>(null);
  const [address, setAddress] = useState("");
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [opened] = useState(() => Date.now()); // to tell whether the wait is over
  useEffect(() => {
    let alive = true;
    api.get<PayoutNetwork[]>("/payout-networks").then(
      (found) => {
        if (alive) setNetworks(found);
      },
      () => undefined, // TRON alone, as before
    );
    api.get<Wallet>("/me/wallet").then(
      (found) => {
        if (alive) setWallet(found);
      },
      (e: unknown) => {
        if (!alive) return;
        if (e instanceof ApiError && e.status === 404) setWallet(null);
        else setError(e);
      },
    );
    return () => {
      alive = false;
    };
  }, [api]);
  const trimmed = address.trim();
  const network = networks.find((n) => n.code === chosenNetwork) ?? networks[0] ?? TRON;
  const looksRight = looksLike(network.code, trimmed);
  const submit = async (event: SyntheticEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setWallet(await api.post<Wallet>("/me/wallet", { address: trimmed, network: network.code }));
      onSaved?.(); // the payout checks include the wallet
      setEditing(false);
      setAddress("");
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  if (wallet === undefined) return error !== null ? <Problem error={error} /> : <Loading label={t("Loading your wallet")} />;
  const form = (
    <form className="form" onSubmit={(e) => void submit(e)}>
      {networks.length > 1 && (
        <label className="field">
          <span>{t("Network")}</span>
          <select
            value={network.code}
            onChange={(e) => {
              setChosenNetwork(e.target.value);
            }}
          >
            {networks.map((n) => (
              <option key={n.code} value={n.code}>
                {n.name}
              </option>
            ))}
          </select>
        </label>
      )}
      <label className="field">
        <span>{t("Wallet address ({name})", { name: network.name })}</span>
        <input
          type="text"
          value={address}
          spellCheck={false}
          autoComplete="off"
          maxLength={42}
          onChange={(e) => {
            setAddress(e.target.value);
          }}
          aria-invalid={trimmed !== "" && !looksRight}
        />
      </label>
      {trimmed !== "" && !looksRight && <p className="muted">{t("An address on this network: {hint}.", { hint: network.hint })}</p>}
      {networks.length > 1 && (
        <p className="muted">{t("Choose the network your wallet receives on: money sent on another network is lost.")}</p>
      )}
      <p className="muted">
        {t("Changing the wallet needs your authenticator code. We email you every change; payouts go only to this wallet.")}
      </p>
      {error !== null && <Problem error={error} />}
      <Button type="submit" busy={busy} disabled={!looksRight}>
        {t("Save wallet")}
      </Button>
    </form>
  );
  return (
    <Card title={t("Payout wallet")}>
      {wallet === null ? (
        <>
          <p>{t("Add the wallet your payouts are sent to.")}</p>
          {form}
        </>
      ) : (
        <>
          <dl className="facts">
            <dt>{t("Address")}</dt>
            <dd>
              <code>{wallet.address}</code>
            </dd>
            <dt>{t("Network")}</dt>
            <dd>{NETWORK_NAMES[wallet.network] ?? wallet.network}</dd>
            <dt>{t("Added")}</dt>
            <dd>{formatDate(wallet.added_at)}</dd>
            {wallet.usable_at !== undefined && wallet.usable_at > opened && (
              <>
                <dt>{t("Payouts to it from")}</dt>
                <dd>{formatDateTime(wallet.usable_at)}</dd>
              </>
            )}
          </dl>
          {editing ? (
            form
          ) : (
            <Button
              variant="secondary"
              onClick={() => {
                setEditing(true);
              }}
            >
              {t("Change wallet")}
            </Button>
          )}
        </>
      )}
    </Card>
  );
}

/** A withdrawal method's charge on an amount, as the server takes it: the
fixed charge plus the percent, rounded up to a whole cent (D-14.25). */
export function methodCharge(amountCents: number, fixedCents: number, percent: string): number {
  const m = /^(\d+)(?:\.(\d+))?$/.exec(percent.trim());
  if (m === null) return fixedCents;
  const decimals = m[2] ?? "";
  const scale = 10n ** BigInt(decimals.length);
  const numerator = BigInt(m[1] ?? "0") * scale + BigInt(decimals === "" ? "0" : decimals);
  const share = BigInt(amountCents) * numerator;
  const denominator = 100n * scale;
  return fixedCents + Number((share + denominator - 1n) / denominator);
}

/** Whether a method takes this amount (a maximum of 0: none). */
export function methodAllows(m: PayMethod, amountCents: number): boolean {
  return amountCents >= m.min_cents && (m.max_cents === 0 || amountCents <= m.max_cents);
}

function AccountPayouts({ account, onChange }: { account: AccountRecord; onChange: () => void }) {
  const t = useT();
  const api = useApi();
  const [methods, setMethods] = useState<PayMethod[]>([]);
  const [chosen, setChosen] = useState<string | null>(null);
  const [eligibility, setEligibility] = useState<Eligibility | null>(null);
  const [payouts, setPayouts] = useState<Payout[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [round, setRound] = useState(0);
  useEffect(() => {
    let alive = true;
    Promise.all([
      api.get<Eligibility>(`/accounts/${account.acc}/payout`),
      api.get<Payout[]>(`/accounts/${account.acc}/payouts`),
      api.get<PayMethod[]>("/payment-methods?kind=withdrawal").catch(() => []),
    ]).then(
      ([e, p, m]) => {
        if (!alive) return;
        setEligibility(e);
        setPayouts(p);
        setMethods(m);
      },
      (e: unknown) => {
        if (alive) setError(e);
      },
    );
    return () => {
      alive = false;
    };
  }, [api, account.acc, round]);
  const act = async (call: () => Promise<unknown>) => {
    setBusy(true);
    setActionError(null);
    try {
      await call();
      setRound((r) => r + 1);
      onChange();
    } catch (e) {
      setActionError(e);
    } finally {
      setBusy(false);
    }
  };
  const title = (
    <>
      <Link href={`/accounts/${account.acc}`}>{account.acc}</Link> · {formatSize(account.size_cents)}{" "}
      {account.product_id}
    </>
  );
  if (eligibility === null || payouts === null) {
    return <Card title={title}>{error !== null ? <Problem error={error} /> : <Loading />}</Card>;
  }
  const pending = payouts.some((p) => p.status === "requested" || p.status === "approved");
  const amount = eligibility.trader_amount_cents;
  const method = methods.find((m) => m.method_id === chosen) ?? methods[0] ?? null;
  const charge = method === null ? 0 : methodCharge(amount, method.fixed_charge_cents, method.percent_charge);
  const fits = method === null || (methodAllows(method, amount) && charge < amount);
  return (
    <Card title={title}>
      <dl className="facts">
        <dt>{t("Payable profit")}</dt>
        <dd>{formatCents(eligibility.payable_cents)}</dd>
        <dt>{t("Your share ({split_percent} %)", { split_percent: eligibility.split_percent })}</dt>
        <dd>{formatCents(eligibility.trader_share_cents)}</dd>
        {eligibility.fee_refund_cents > 0 && (
          <>
            <dt>{t("Fee refund")}</dt>
            <dd>{formatCents(eligibility.fee_refund_cents)}</dd>
          </>
        )}
        {method !== null && charge > 0 && (
          <>
            <dt>{t("{name} charge", { name: method.name })}</dt>
            <dd>{formatCents(charge)}</dd>
          </>
        )}
        <dt>{t("You receive")}</dt>
        <dd>
          <strong>{formatCents(amount - charge)}</strong>
        </dd>
        {eligibility.opens_at !== null && !eligibility.eligible && (
          <>
            <dt>{t("Next payout window")}</dt>
            <dd>{formatDate(eligibility.opens_at)}</dd>
          </>
        )}
      </dl>
      <ul className="checks" aria-label={t("Payout checks")}>
        {eligibility.checks.map((c) => (
          <li key={c.name} className={`check-${c.status}`}>
            <strong>{CHECK_TEXT[c.status] ?? c.status}:</strong> {t(c.detail)}
          </li>
        ))}
      </ul>
      {actionError !== null && <Problem error={actionError} />}
      {eligibility.eligible && !pending && methods.length > 1 && (
        <fieldset className="segmented" aria-label={t("Withdrawal method")}>
          {methods.map((m) => (
            <label key={m.method_id} className="segment">
              <input
                type="radio"
                name={`method-${account.acc}`}
                checked={method?.method_id === m.method_id}
                onChange={() => {
                  setChosen(m.method_id);
                }}
              />
              <span>{m.name}</span>
            </label>
          ))}
        </fieldset>
      )}
      {eligibility.eligible && !pending && !fits && (
        <Notice>{method.max_cents > 0
              ? t("{name} takes payouts from {min} to {max}.", { name: method.name, min: formatCents(method.min_cents), max: formatCents(method.max_cents) })
              : t("{name} takes payouts from {min}.", { name: method.name, min: formatCents(method.min_cents) })}</Notice>
      )}
      {eligibility.eligible && !pending && (
        <Button
          busy={busy}
          disabled={!fits}
          onClick={() =>
            void act(() =>
              api.post<Payout>(`/accounts/${account.acc}/payouts`, method === null ? undefined : { method: method.method_id }),
            )
          }
        >{t("Request payout of {amount}", { amount: formatCents(amount - charge) })}</Button>
      )}
      {pending && <Notice>{t("A payout of this account is in progress. New orders wait until it is taken out.")}</Notice>}
    </Card>
  );
}

/** All the trader's payouts and their lifetime totals (D-15.88). */
export interface MyPayouts {
  payouts: Payout[];
  totals: { paid_cents: number; paid_count: number; in_progress_cents: number; first_paid_at: number | null; last_paid_at: number | null };
}

const GOING: [string, string, PayoutStatus[]] = ["going", tk("In progress"), ["requested", "approved", "debited", "sent"]];
const PAYOUT_TABS: [string, string, PayoutStatus[]][] = [
  GOING,
  ["paid", tk("Paid"), ["paid"]],
  ["ended", tk("Not paid"), ["denied", "cancelled", "failed"]],
];

/** Payout history (D-15.88, as the references' payout tabs): lifetime
totals, then the trader's payouts of every account by state: in progress,
paid (each with its statement) and not paid (denied, cancelled, failed). */
function PayoutHistory({ onChange }: { onChange: () => void }) {
  const t = useT();
  const api = useApi();
  const [mine, setMine] = useState<MyPayouts | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [tab, setTab] = useState("going");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let alive = true;
    api.get<MyPayouts>("/me/payouts").then(
      (got) => {
        if (!alive) return;
        setMine(got);
        if (!got.payouts.some((p) => GOING[2].includes(p.status)) && got.payouts.some((p) => p.status === "paid")) setTab("paid");
      },
      (e: unknown) => {
        if (alive) setError(e);
      },
    );
    return () => {
      alive = false;
    };
  }, [api]);
  if (mine === null) return <Card title={t("Payout history")}>{error !== null ? <Problem error={error} /> : <Loading />}</Card>;
  const chosen = PAYOUT_TABS.find(([key]) => key === tab) ?? GOING;
  const shown = mine.payouts.filter((p) => chosen[2].includes(p.status));
  const cancel = async (po: string) => {
    setBusy(true);
    setError(null);
    try {
      await api.post<Payout>(`/me/payouts/${po}/cancel`);
      onChange();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title={t("Payout history")}>
      <dl className="facts">
        <dt>{t("Paid to you, in all")}</dt>
        <dd>
          <strong>{formatCents(mine.totals.paid_cents)}</strong>
        </dd>
        <dt>{t("Payouts paid")}</dt>
        <dd>{mine.totals.paid_count}</dd>
        <dt>{t("In progress")}</dt>
        <dd>{formatCents(mine.totals.in_progress_cents)}</dd>
        {mine.totals.last_paid_at !== null && (
          <>
            <dt>{t("Last paid")}</dt>
            <dd>{formatDate(mine.totals.last_paid_at)}</dd>
          </>
        )}
      </dl>
      <fieldset className="segmented">
        <legend className="visually-hidden">{t("Show payouts")}</legend>
        {PAYOUT_TABS.map(([key, label, states]) => (
          <label key={key} className="segment">
            <input type="radio" name="payout-tab" checked={chosen[0] === key} onChange={() => { setTab(key); }} />
            <span>
              {t(label)} ({mine.payouts.filter((p) => states.includes(p.status)).length})
            </span>
          </label>
        ))}
      </fieldset>
      {error !== null && <Problem error={error} />}
      {shown.length === 0 ? (
        <p className="muted">{t("None.")}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <caption className="visually-hidden">{t("Payout history")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("Payout")}</th>
                <th scope="col">{t("Account")}</th>
                <th scope="col">{t("Amount")}</th>
                <th scope="col">{t("Status")}</th>
                <th scope="col">{t("Requested")}</th>
                <th scope="col">
                  <span className="visually-hidden">{t("Actions")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {shown.map((p) => (
                <tr key={p.po}>
                  <th scope="row">{p.po}</th>
                  <td>
                    <Link href={`/accounts/${p.acc}`}>{p.acc}</Link>
                  </td>
                  <td>{formatCents(p.net_cents ?? p.trader_amount_cents)}</td>
                  <td>
                    {t(PAYOUT_TEXT[p.status])}
                    {p.failure !== null && ` (${p.failure})`}
                  </td>
                  <td>{formatDate(p.requested_at)}</td>
                  <td>
                    {p.status === "paid" && <Link href={`/payouts/${p.po}`}>{t("Statement")}</Link>}
                    {p.status === "requested" && (
                      <Button variant="quiet" busy={busy} onClick={() => void cancel(p.po)}>
                        {t("Cancel")}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
