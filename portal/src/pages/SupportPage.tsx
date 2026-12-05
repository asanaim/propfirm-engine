import { useEffect, useState } from "react";
import { useApi, useMe } from "../api/ApiProvider";
import { ApiError } from "../api/client";
import { Button, Card, Loading, Notice } from "../components/ui";
import { formatDate } from "../lib/money";
import { encodeFile, MAX_FILE, saveFile } from "../lib/files";
import { Link, navigate } from "../router";
import { Gate } from "./TraderPages";
import { useT } from "../components/Language";
import { tk } from "../lib/i18n";

/** Support (rule AC21; D-15.7): tickets with files and a reply thread, as
FTMO's and FundedNext's client areas have; a breach or a denied payout is
disputed here, and a decision appealed once. */

export type TicketStatus = "pending" | "answered" | "closed";
export type DisputeStage = "open" | "decided" | "appealed" | "final";

export interface TicketRow {
  tkt: string;
  category: string;
  subject: string;
  acc: string | null;
  po: string | null;
  created_at: number;
  last_at: number;
  status: TicketStatus;
  dispute: DisputeStage | null;
}

export interface TicketDetail extends TicketRow {
  appeal_until: number | null;
  /** the decision may be appealed now */
  appealable: boolean;
  messages: { id: number; from: "staff" | "trader"; author: string; body: string; at: number; files: { id: number; name: string; mime: string; size: number }[] }[];
  steps: { kind: string; at: number; outcome: string | null }[];
}

export interface Disputable {
  category: "breach_dispute" | "payout_dispute";
  acc: string;
  po?: string;
  until: number;
}

/** Categories a trader picks; the two disputes need a breach or a denied payout. */
export const CATEGORIES: [string, string][] = [
  ["general", tk("General question")],
  ["billing", tk("Billing and orders")],
  ["technical", tk("Platform or technical")],
  ["rules", tk("Trading rules")],
  ["kyc", tk("Identity check")],
  ["payout", tk("Payouts")],
  ["access", tk("Sign-in and access")],
  ["complaint", tk("Complaint")],
  ["breach_dispute", tk("Dispute a breach")],
  ["payout_dispute", tk("Dispute a denied payout")],
];

export function categoryName(id: string): string {
  return CATEGORIES.find(([k]) => k === id)?.[1] ?? id;
}

/** What the trader sees for a ticket's state, in words. */
export function stateText(t: Pick<TicketRow, "status" | "dispute">): string {
  if (t.dispute === "open") return tk("Being reviewed");
  if (t.dispute === "decided") return tk("Decided");
  if (t.dispute === "appealed") return tk("Appeal in review");
  if (t.dispute === "final") return tk("Final decision");
  return { pending: tk("Waiting for us"), answered: tk("Answered"), closed: tk("Closed") }[t.status];
}

/** A disputable item as a choice: its account, and its payout if one. */
export function targetLabel(d: Disputable): string {
  const what = d.category === "breach_dispute" ? `Breach of ${d.acc}` : `Payout ${d.po ?? ""} on ${d.acc}`;
  return `${what}, until ${formatDate(d.until)}`;
}

function message(exc: unknown): string {
  return exc instanceof ApiError ? exc.message : tk("Not sent. Try again.");
}

function FilePicker({ files, onChange }: { files: File[]; onChange: (f: File[]) => void }) {
  const t = useT();
  const tooBig = files.some((f) => f.size > MAX_FILE);
  return (
    <label className="field">
      <span>{t("Files: PNG, JPEG or PDF, up to 3, 4 MB each")}</span>
      <input
        type="file"
        multiple
        accept="image/png,image/jpeg,application/pdf"
        onChange={(e) => {
          onChange(Array.from(e.target.files ?? []).slice(0, 3));
        }}
      />
      {tooBig ? <span className="muted">{t("A file is larger than 4 MB.")}</span> : null}
    </label>
  );
}

export function SupportPage() {
  const t = useT();
  const me = useMe();
  return (
    <Gate title={t("Support")} back="/support" me={me}>
      {() => <SupportDesk />}
    </Gate>
  );
}

function SupportDesk() {
  const t = useT();
  const api = useApi();
  const [tickets, setTickets] = useState<TicketRow[] | null>(null);
  const [disputable, setDisputable] = useState<Disputable[]>([]);
  const [category, setCategory] = useState("general");
  const [target, setTarget] = useState(0);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.get<TicketRow[]>("/me/tickets").then(
      (r) => {
        if (live) setTickets(r);
      },
      () => {
        if (live) setTickets([]);
      },
    );
    api.get<Disputable[]>("/me/tickets/disputable").then(
      (r) => {
        if (live) setDisputable(r);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);
  const isDispute = category === "breach_dispute" || category === "payout_dispute";
  const targets = disputable.filter((d) => d.category === category);
  const chosen = targets[target];
  const ready = subject.trim().length >= 3 && body.trim().length > 0 && !files.some((f) => f.size > MAX_FILE) && (!isDispute || chosen !== undefined);
  async function send() {
    setBusy(true);
    setError(null);
    try {
      const encoded = await Promise.all(files.map(encodeFile));
      const made = await api.post<{ tkt: string }>("/me/tickets", {
        category,
        subject: subject.trim(),
        body: body.trim(),
        files: encoded,
        ...(isDispute && chosen !== undefined ? (chosen.po !== undefined ? { po: chosen.po } : { acc: chosen.acc }) : {}),
      });
      navigate(`/support/${made.tkt}`);
    } catch (exc) {
      setError(t(message(exc)));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="page">
      <h1>{t("Support")}</h1>
      <p className="muted">{t("We answer in the ticket and email you when we do. A breach or a denied payout is disputed here, once, by the date shown.")}</p>
      {tickets === null ? <Loading /> : null}
      {tickets !== null && tickets.length > 0 ? (
        <div className="table-wrap">
          <table>
            <caption className="visually-hidden">{t("Your tickets")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("Ticket")}</th>
                <th scope="col">{t("Subject")}</th>
                <th scope="col">{t("Last message")}</th>
                <th scope="col">{t("State")}</th>
              </tr>
            </thead>
            <tbody>
              {tickets.map((row) => (
                <tr key={row.tkt}>
                  <th scope="row">
                    <Link href={`/support/${row.tkt}`}>{row.tkt}</Link>
                  </th>
                  <td>
                    {row.subject}
                    <div className="muted">{t(categoryName(row.category))}</div>
                  </td>
                  <td>{formatDate(row.last_at)}</td>
                  <td>{t(stateText(row))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      <Card
        title={t("New ticket")}
        actions={
          <Button busy={busy} disabled={!ready} onClick={() => void send()}>
            {t("Send")}
          </Button>
        }
      >
        <label className="field">
          <span>{t("Category")}</span>
          <select
            value={category}
            onChange={(e) => {
              setCategory(e.target.value);
              setTarget(0);
            }}
          >
            {CATEGORIES.map(([k, label]) => (
              <option key={k} value={k}>
                {t(label)}
              </option>
            ))}
          </select>
        </label>
        {isDispute ? (
          targets.length === 0 ? (
            <Notice>{t("{reason} A dispute is raised once, within the time the trading terms allow.", { reason: category === "breach_dispute" ? t("No breach of yours can be disputed now.") : t("No denied payout of yours can be disputed now.") })}</Notice>
          ) : (
            <label className="field">
              <span>{category === "breach_dispute" ? t("Breached account") : t("Denied payout")}</span>
              <select
                value={target}
                onChange={(e) => {
                  setTarget(Number(e.target.value));
                }}
              >
                {targets.map((d, i) => (
                  <option key={`${d.acc}-${d.po ?? ""}`} value={i}>
                    {targetLabel(d)}
                  </option>
                ))}
              </select>
            </label>
          )
        ) : null}
        <label className="field">
          <span>{t("Subject")}</span>
          <input
            value={subject}
            maxLength={120}
            onChange={(e) => {
              setSubject(e.target.value);
            }}
          />
        </label>
        <label className="field">
          <span>{t("Message")}</span>
          <textarea
            rows={5}
            maxLength={5000}
            value={body}
            onChange={(e) => {
              setBody(e.target.value);
            }}
          />
        </label>
        <FilePicker files={files} onChange={setFiles} />
        {error !== null ? <Notice tone="error">{error}</Notice> : null}
      </Card>
    </div>
  );
}

export function TicketPage({ tkt }: { tkt: string }) {
  const t = useT();
  const me = useMe();
  return (
    <Gate title={t("Support")} back={`/support/${tkt}`} me={me}>
      {() => <TicketThread tkt={tkt} />}
    </Gate>
  );
}

function TicketThread({ tkt }: { tkt: string }) {
  const t = useT();
  const api = useApi();
  const [ticket, setTicket] = useState<TicketDetail | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [round, setRound] = useState(0);
  const [reply, setReply] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.get<TicketDetail>(`/me/tickets/${tkt}`).then(
      (r) => {
        if (live) setTicket(r);
      },
      (exc: unknown) => {
        if (live) setFailed(message(exc)); // translated where shown
      },
    );
    return () => {
      live = false;
    };
  }, [api, tkt, round]);
  if (failed !== null) return <Notice tone="error">{t(failed)}</Notice>;
  if (ticket === null) return <Loading />;
  const act = async (run: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await run();
      setReply("");
      setFiles([]);
      setReason("");
      setRound((r) => r + 1);
    } catch (exc) {
      setError(t(message(exc)));
    } finally {
      setBusy(false);
    }
  };
  const download = async (id: number) => {
    try {
      saveFile(await api.get<{ name: string; mime: string; data: string }>(`/me/tickets/${tkt}/files/${String(id)}`));
    } catch (exc) {
      setError(t(message(exc)));
    }
  };
  return (
    <div className="page narrow">
      <p>
        <Link href="/support">{t("Support")}</Link>
      </p>
      <h1>{ticket.subject}</h1>
      <p className="muted">
        {ticket.tkt}, {t(categoryName(ticket.category))}
        {ticket.acc !== null ? `, ${ticket.acc}` : ""}
        {ticket.po !== null ? `, ${ticket.po}` : ""}. {t(stateText(ticket))}.
      </p>
      <ol className="thread">
        {ticket.messages.map((m) => (
          <li key={m.id} className={m.from === "staff" ? "thread-firm" : "thread-you"}>
            <div className="muted">
              {m.from === "staff" ? "pipridge support" : t("You")}, {formatDate(m.at)}
            </div>
            <p className="thread-body">{m.body}</p>
            {m.files.map((f) => (
              <Button key={f.id} variant="quiet" onClick={() => void download(f.id)}>
                {f.name}
              </Button>
            ))}
          </li>
        ))}
      </ol>
      {error !== null ? <Notice tone="error">{error}</Notice> : null}
      {ticket.appealable && ticket.appeal_until !== null ? (
        <Card
          title={t("Appeal the decision")}
          actions={
            <Button busy={busy} disabled={reason.trim().length === 0} onClick={() => void act(() => api.post(`/me/tickets/${tkt}/appeal`, { reason: reason.trim() }))}>
              {t("Appeal")}
            </Button>
          }
        >
          <p className="muted">{t("Once, until {appeal_until}. A team lead who did not make the first decision reviews it, and that decision is final.", { appeal_until: formatDate(ticket.appeal_until) })}</p>
          <label className="field">
            <span>{t("Why the decision should change")}</span>
            <textarea
              rows={4}
              maxLength={5000}
              value={reason}
              onChange={(e) => {
                setReason(e.target.value);
              }}
            />
          </label>
        </Card>
      ) : null}
      {ticket.status !== "closed" ? (
        <Card
          title={t("Reply")}
          actions={
            <>
              <Button variant="secondary" disabled={busy} onClick={() => void act(() => api.post(`/me/tickets/${tkt}/close`))}>
                {t("Close ticket")}
              </Button>
              <Button
                busy={busy}
                disabled={reply.trim().length === 0 || files.some((f) => f.size > MAX_FILE)}
                onClick={() =>
                  void act(async () => {
                    const encoded = await Promise.all(files.map(encodeFile));
                    await api.post(`/me/tickets/${tkt}/messages`, { body: reply.trim(), files: encoded });
                  })
                }
              >
                {t("Send")}
              </Button>
            </>
          }
        >
          <label className="field">
            <span>{t("Message")}</span>
            <textarea
              rows={4}
              maxLength={5000}
              value={reply}
              onChange={(e) => {
                setReply(e.target.value);
              }}
            />
          </label>
          <FilePicker files={files} onChange={setFiles} />
        </Card>
      ) : (
        <Notice>{t("This ticket is closed. Open a new one on the Support page if you need us again.")}</Notice>
      )}
    </div>
  );
}
