import { useEffect, useState } from "react";
import { useApi } from "../api/ApiProvider";
import type { SiteSection } from "../pages/OverviewPage";
import { useSitePath, useT } from "./Language";
import { tk, type Translate } from "../lib/i18n";
import { formatDate } from "../lib/money";
import { setSignInWays } from "../auth/session";

/** Maintenance and registration in force (rule AC17). */
export interface SiteStatus {
  maintenance: boolean;
  registration_open: boolean;
  registering: boolean;
  selling: boolean;
  /** D-14.23: published when the payout reserve is short, never silent. */
  payouts_delayed?: boolean;
  payouts_delayed_since?: number | null;
  /** Rule AC03: published changes of trading conditions. */
  trading_notices?: TradingNotice[];
  /** Rule AC26 (D-15.44): the ways traders may sign in. */
  sign_in?: string[];
}

export interface TradingNotice {
  config_version: string;
  effective_at: number;
  summary: string;
  /** Computed from the settings announced. */
  changes?: string[];
}

export type ClosedKind = "maintenance" | "registration_closed";

export const OPEN: SiteStatus = { maintenance: false, registration_open: true, registering: true, selling: true };

/** The site status, and the text of the two closed pages as approved.
While loading, or if the status cannot be read, the site counts as open:
the engine refuses closed actions on its own. */
export function useSiteStatus(): { status: SiteStatus; pages: Partial<Record<ClosedKind, SiteSection>>; contact: Record<string, string> } {
  const api = useApi();
  const sitePath = useSitePath();
  const [status, setStatus] = useState<SiteStatus>(OPEN);
  const [pages, setPages] = useState<Partial<Record<ClosedKind, SiteSection>>>({});
  const [contact, setContact] = useState<Record<string, string>>({});
  useEffect(() => {
    let live = true;
    api.get<SiteStatus>("/site/status").then(
      (s) => {
        if (!live) return;
        setStatus(s);
        setSignInWays(s.sign_in ?? []);
      },
      () => undefined,
    );
    api.get<Partial<Record<ClosedKind | "contact", SiteSection>>>(sitePath).then(
      (s) => {
        if (!live) return;
        setContact(s.contact?.fields ?? {});
        const kept: Partial<Record<ClosedKind, SiteSection>> = {};
        if (s.maintenance !== undefined) kept.maintenance = s.maintenance;
        if (s.registration_closed !== undefined) kept.registration_closed = s.registration_closed;
        setPages(kept);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api, sitePath]);
  return { status, pages, contact };
}

/** The firm's contact details in the footer (set under General in the back
office); empty fields, and the whole line when none is set, are left out. */
export function FooterContact({ contact }: { contact: Record<string, string> }) {
  const name = contact.company_name ?? "";
  const address = contact.address ?? "";
  const email = contact.support_email ?? "";
  // the status page hosted outside the firm's server (D-15.103): it still
  // answers when this site does not
  const t = useT();
  const status = /^https:\/\//.test(contact.status_url ?? "") ? (contact.status_url ?? "") : "";
  if (name === "" && address === "" && email === "" && status === "") return null;
  const before = name !== "" || address !== "";
  return (
    <p className="footer-contact">
      {[name, address].filter((t) => t !== "").join(", ")}
      {email !== "" ? (
        <>
          {before ? " · " : ""}
          <a href={`mailto:${email}`}>{email}</a>
        </>
      ) : null}
      {status !== "" ? (
        <>
          {before || email !== "" ? " · " : ""}
          <a href={status} target="_blank" rel="noopener noreferrer">
            {t("System status")}
          </a>
        </>
      ) : null}
    </p>
  );
}

const DEFAULTS: Record<ClosedKind, { title: string; message: string }> = {
  maintenance: {
    title: tk("We are doing some maintenance"),
    message: tk("New registrations and challenge purchases are paused for a short while. If you have an account, you can sign in, trade and request payouts as usual."),
  },
  registration_closed: {
    title: tk("Registration is closed for now"),
    message: tk("We are not taking new traders at the moment. Please come back soon. If you already have an account, sign in as usual."),
  },
};

/** The maintenance or registration closed page, in the approved words when there are any. */
export function ClosedPage({ kind, page }: { kind: ClosedKind; page: SiteSection | undefined }) {
  const t = useT();
  const fields = page?.fields ?? {};
  // approved words are shown as approved; the built-in ones are translated
  const title = fields.title ?? t(DEFAULTS[kind].title);
  const message = fields.message ?? t(DEFAULTS[kind].message);
  const image = fields.image ?? "";
  return (
    <section className="closed-page" aria-labelledby="closed-title" data-kind={kind}>
      {image !== "" ? <img className="closed-image" src={image} alt="" /> : null}
      <h1 id="closed-title">{title}</h1>
      <p className="lead">{message}</p>
    </section>
  );
}

/** A line across the top of every page while the site is under maintenance. */
export function MaintenanceBanner({ status }: { status: SiteStatus }) {
  const t = useT();
  if (!status.maintenance) return null;
  return (
    <div className="maintenance-banner" role="status">
      {t("Maintenance: new registrations and challenge purchases are paused. Sign in, trading and payouts work as usual.")}
    </div>
  );
}

/** Rule AC03: each published change of trading conditions, with its date,
across the top of every page until a week after it takes effect. */
export function TradingNoticeBanner({ status }: { status: SiteStatus }) {
  const t = useT();
  const notices = status.trading_notices ?? [];
  if (notices.length === 0) return null;
  return (
    <div className="maintenance-banner" role="note" aria-label={t("Trading condition changes")}>
      {notices.map((n) => (
        <p key={n.config_version} style={{ margin: "0.15rem 0 0.45rem", whiteSpace: "pre-wrap" }}>
          <strong>
            {t("Trading conditions change from {when} UTC:", {
              when: new Date(n.effective_at).toISOString().slice(0, 16).replace("T", " "),
            })}
          </strong>
          {[...(n.changes ?? []), ...(n.summary === "" ? [] : [n.summary])].map((line) => `\n${line}`).join("")}
        </p>
      ))}
    </div>
  );
}

/** The words shown on the payouts page while payouts are delayed (D-14.23),
in the trader's language, the date as every other date on the portal. */
export function payoutDelayText(since: number | null | undefined, t: Translate): string {
  return since
    ? t("Payouts are taking longer than usual since {date}. Every approved payout will be paid, in the order it was requested; you do not need to request again.", { date: formatDate(since) })
    : t("Payouts are taking longer than usual. Every approved payout will be paid, in the order it was requested; you do not need to request again.");
}

/** One website section's approved fields (empty until approved, or if
/site cannot be read: callers fall back to their own words). */
export function useSection(name: string): Record<string, string> {
  const api = useApi();
  const sitePath = useSitePath();
  const [fields, setFields] = useState<Record<string, string>>({});
  useEffect(() => {
    let live = true;
    api.get<Record<string, SiteSection | undefined>>(sitePath).then(
      (s) => {
        if (live) setFields(s[name]?.fields ?? {});
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api, name, sitePath]);
  return fields;
}
