import { Box, InputAdornment, List, ListItemButton, ListItemIcon, ListItemText, ListSubheader, TextField, Typography } from "@mui/material";
import { Fragment, type ReactNode, useContext, useEffect, useState } from "react";
import { BackOfficeContext } from "./context";
import { money, parseCents } from "./format";
import { ICONS, SIZE, STROKE } from "./icons";
import { type Hit, search } from "./places";

/** How long typing pauses before records are looked up. */
export const TRADER_DELAY_MS = 200;
const LOOKUP_LIMIT = 5;
/** The largest amount looked up, as the API's bound (10 billion dollars). */
export const MAX_SEARCH_CENTS = 1_000_000_000_000;

interface TraderRow {
  cif: string;
  full_name: string;
  email: string;
}

interface TicketRow {
  tkt: string;
  subject: string;
  status: string;
}

interface TxRow {
  ref: string;
  type: string;
  cif: string;
  amount_cents: number;
  status: string;
}

/** Traders as hits: name, then email and CIF; they open the trader's file. */
export function traderHits(rows: readonly TraderRow[]): Hit[] {
  return rows.map((t) => ({ label: `${t.full_name} · ${t.email} · ${t.cif}`, group: "Trader", path: `/traders?cif=${t.cif}`, icon: "traders" }));
}

/** Tickets as hits: reference, subject and status; they open the ticket. */
export function ticketHits(rows: readonly TicketRow[]): Hit[] {
  return rows.map((t) => ({ label: `${t.tkt} · ${t.subject} · ${t.status}`, group: "Ticket", path: `/tickets?open=${t.tkt}`, icon: "tickets" }));
}

/** "chargeback_fee" as "Chargeback fee". */
function kindLabel(type: string): string {
  const words = type.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Money movements as hits: kind, reference, amount, trader and status;
they open the transaction log at that one movement. */
export function transactionHits(rows: readonly TxRow[]): Hit[] {
  return rows.map((r) => ({
    label: `${kindLabel(r.type)} ${r.ref} · ${money(r.amount_cents)} · ${r.cif} · ${r.status}`,
    group: "Transaction",
    path: `/transactions?ref=${r.ref}`,
    icon: "transactions",
  }));
}

/** The exact amount a query names, in cents, when it is an amount the API
will look up; otherwise null. */
export function wantedCents(query: string): number | null {
  const cents = parseCents(query);
  return cents !== null && cents <= MAX_SEARCH_CENTS ? cents : null;
}

/** Whether a query is worth a trader lookup: 2 characters or more, not a page name only. */
export function wantsTraders(query: string): boolean {
  return query.trim().length >= 2;
}

/** The label with the parts that match a query word in bold. */
export function highlight(label: string, query: string): ReactNode {
  const wanted = query.toLowerCase().split(/[^a-z0-9@.]+/).filter((w) => w.length > 0);
  if (wanted.length === 0) return label;
  const lower = label.toLowerCase();
  const marks = new Array<boolean>(label.length).fill(false);
  for (const w of wanted) {
    const at = lower.indexOf(w);
    if (at >= 0) for (let i = at; i < at + w.length; i++) marks[i] = true;
  }
  const parts: ReactNode[] = [];
  let i = 0;
  while (i < label.length) {
    const bold = marks[i] === true;
    let j = i;
    while (j < label.length && (marks[j] === true) === bold) j++;
    const text = label.slice(i, j);
    parts.push(bold ? <strong key={i}>{text}</strong> : text);
    i = j;
  }
  return <>{parts}</>;
}

const ORDER: Hit["group"][] = ["Record", "Recent", "Trader", "Transaction", "Ticket", "Page", "Setting"];
const HEADINGS: Record<Hit["group"], string> = {
  Record: "Reference",
  Recent: "Recent",
  Trader: "Traders",
  Transaction: "Transactions",
  Ticket: "Support tickets",
  Page: "Pages",
  Setting: "Settings",
};

/** Hits grouped under headings, in a fixed group order, keeping each group's ranking. */
export function grouped(hits: readonly Hit[]): Hit[] {
  return ORDER.flatMap((g) => hits.filter((h) => h.group === g));
}

/** Hits from one API lookup, fetched once typing pauses; none while the
query is not worth it (`url` null) or when the lookup fails. */
function useLookup(url: string | null, toHits: (data: unknown) => Hit[]): Hit[] {
  const api = useContext(BackOfficeContext)?.api ?? null; // none: pages and settings only
  const [found, setFound] = useState<{ url: string; hits: Hit[] }>({ url: "", hits: [] });
  useEffect(() => {
    if (api === null || url === null) return;
    let live = true;
    const timer = window.setTimeout(() => {
      api.get<unknown>(url).then(
        (data) => {
          if (live) setFound({ url, hits: toHits(data) });
        },
        () => {
          if (live) setFound({ url, hits: [] });
        },
      );
    }, TRADER_DELAY_MS);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [api, url, toHits]);
  return url !== null && found.url === url ? found.hits : [];
}

/** The lookups a query makes, each null when that kind is not looked up:
traders and tickets by text of 2 letters or more, money movements by an
exact amount; each only when the login may open its screen. */
export function lookupUrls(query: string, screens: ReadonlySet<string>): { traders: string | null; tickets: string | null; transactions: string | null } {
  const q = encodeURIComponent(query.trim());
  const text = wantsTraders(query);
  const cents = wantedCents(query);
  const limit = `limit=${LOOKUP_LIMIT.toString()}`;
  return {
    traders: text && screens.has("traders") ? `/staff/traders?q=${q}&${limit}` : null,
    tickets: text && screens.has("tickets") ? `/staff/tickets?q=${q}&${limit}` : null,
    transactions: cents !== null && screens.has("transactions") ? `/staff/reports/transactions?amount_cents=${cents.toString()}&${limit}` : null,
  };
}

const fromTraders = (data: unknown) => traderHits((data as { traders: TraderRow[] }).traders);
const fromTickets = (data: unknown) => ticketHits(data as TicketRow[]);
const fromTransactions = (data: unknown) => transactionHits((data as { rows: TxRow[] }).rows);

export function Results({ screens, onGo }: { screens: ReadonlySet<string>; onGo: (hit: Hit) => void }) {
  const [query, setQuery] = useState("");
  const [at, setAt] = useState(0);
  const urls = lookupUrls(query, screens);
  const traders = useLookup(urls.traders, fromTraders);
  const tickets = useLookup(urls.tickets, fromTickets);
  const transactions = useLookup(urls.transactions, fromTransactions);
  const hits = grouped([...search(query, screens), ...traders, ...transactions, ...tickets]);
  const chosen = Math.min(at, Math.max(hits.length - 1, 0));
  return (
    <Box sx={{ p: 1.5 }}>
      <TextField
        autoFocus
        fullWidth
        placeholder="Search pages, settings, traders, tickets, an amount such as 250.00, or a reference such as ORD00000042"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setAt(0);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setAt((n) => Math.min(n + 1, hits.length - 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setAt((n) => Math.max(n - 1, 0));
          } else if (e.key === "Enter") {
            e.preventDefault();
            const hit = hits[chosen];
            if (hit !== undefined) onGo(hit);
          }
        }}
        slotProps={{
          input: {
            startAdornment: (
              <InputAdornment position="start">
                <ICONS.search size={18} strokeWidth={STROKE} aria-hidden="true" />
              </InputAdornment>
            ),
          },
          htmlInput: { "aria-label": "Search the Office" },
        }}
      />
      {query.trim() !== "" && hits.length === 0 ? (
        <Typography variant="body2" color="text.secondary" sx={{ p: 1.5 }}>
          Nothing matches. Try fewer letters, a trader's email, an exact amount, or a reference with all 8 digits, for example PO00000042.
        </Typography>
      ) : null}
      <List dense role="listbox" aria-label="Results" sx={{ maxHeight: "55vh", overflowY: "auto" }}>
        {hits.map((h, i) => {
          const Glyph = ICONS[h.icon];
          const head = i === 0 || hits[i - 1]?.group !== h.group;
          return (
            <Fragment key={`${h.group}${h.path}${h.label}`}>
              {head ? (
                <ListSubheader disableSticky sx={{ lineHeight: "28px", bgcolor: "transparent" }}>
                  {HEADINGS[h.group]}
                </ListSubheader>
              ) : null}
              <ListItemButton
                selected={i === chosen}
                role="option"
                aria-selected={i === chosen}
                onMouseEnter={() => {
                  setAt(i);
                }}
                onClick={() => {
                  onGo(h);
                }}
              >
                <ListItemIcon sx={{ minWidth: 36 }}>
                  <Glyph size={SIZE} strokeWidth={STROKE} aria-hidden="true" />
                </ListItemIcon>
                <ListItemText primary={highlight(h.label, query)} />
              </ListItemButton>
            </Fragment>
          );
        })}
      </List>
      <Typography variant="caption" color="text.secondary" sx={{ px: 1.5 }}>
        ↑ ↓ to move · Enter to open · Esc to close
      </Typography>
    </Box>
  );
}

