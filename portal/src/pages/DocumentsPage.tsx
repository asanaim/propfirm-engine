import { Award, BadgeCheck, FileSignature, Receipt, ShieldCheck, ShieldX } from "lucide-react";
import { useEffect, useState } from "react";
import { useApi } from "../api/ApiProvider";
import { useMe } from "../api/ApiProvider";
import { useT } from "../components/Language";
import { Problem } from "../components/Problem";
import { Button, Card, Loading, Notice } from "../components/ui";
import { tk } from "../lib/i18n";
import { formatCents, formatDate, formatSize } from "../lib/money";
import { Link } from "../router";
import { Gate, productName } from "./TraderPages";

/** Documents (D-15.26), as FTMO and FundedNext keep them in the client
area: a certificate for each stage passed, each funded account opened and
each payout paid, each with a code anyone can check it by; the signed
funded agreements; the invoices. Drawn from the records by the API. */

export type DocumentKind = "pass" | "funded" | "payout" | "agreement" | "invoice";

export interface TraderDocument {
  kind: DocumentKind;
  ref: string;
  acc: string | null;
  at: number;
  product_id: string | null;
  size_cents: number | null;
  stage: string | null;
  amount_cents: number | null;
  code: string | null;
  /** The template version signed, for an agreement (D-15.74). */
  version?: string | null;
}

/** "Version 4" from a template name such as funded-agreement-v4; the name
itself when it has no number. */
export function versionLabel(template: string): string {
  const m = /-v(\d+)$/.exec(template);
  return m === null ? template : `v${m[1]}`;
}

export interface Documents {
  holder: string;
  sealed: boolean;
  documents: TraderDocument[];
}

export interface Verified {
  code: string;
  kind: "pass" | "funded" | "payout";
  holder: string;
  product_id: string | null;
  size_cents: number | null;
  stage: string | null;
  amount_cents: number | null;
  at: number;
}

const KIND: Record<DocumentKind, string> = {
  pass: tk("Certificate of achievement"),
  funded: tk("Funded trader certificate"),
  payout: tk("Payout certificate"),
  agreement: tk("Funded agreement"),
  invoice: tk("Invoice"),
};
const STAGE: Record<string, string> = { s1: tk("Stage 1"), s2: tk("Stage 2"), funded: tk("Funded") };
const CERTIFICATES: DocumentKind[] = ["pass", "funded", "payout"];

/** Where a document opens. */
export function documentHref(d: Pick<TraderDocument, "kind" | "ref">): string {
  if (d.kind === "invoice") return `/billing/${d.ref}`;
  if (d.kind === "agreement") return `/documents/agreement/${d.ref}`;
  return `/documents/${d.ref}`;
}

/** The check page's address for a code, on this site. */
export function verifyUrl(code: string, origin: string = window.location.origin): string {
  return `${origin}/verify/${code}`;
}

function useDocuments(enabled: boolean): { found: Documents | null; error: unknown } {
  const api = useApi();
  const [found, setFound] = useState<Documents | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    if (!enabled) return;
    let live = true;
    api.get<Documents>("/me/documents").then(
      (d) => {
        if (live) setFound(d);
      },
      (e: unknown) => {
        if (live) setError(e);
      },
    );
    return () => {
      live = false;
    };
  }, [api, enabled]);
  return { found, error };
}

function Icon({ kind }: { kind: DocumentKind }) {
  if (kind === "invoice") return <Receipt aria-hidden="true" />;
  if (kind === "agreement") return <FileSignature aria-hidden="true" />;
  if (kind === "funded") return <BadgeCheck aria-hidden="true" />;
  return <Award aria-hidden="true" />;
}

/** One line about what a document is for: the product and size, or the amount. */
function Summary({ d }: { d: TraderDocument }) {
  const t = useT();
  const parts: string[] = [];
  if (d.kind === "pass" && d.stage !== null) parts.push(t("{stage} passed", { stage: t(STAGE[d.stage] ?? d.stage) }));
  if (d.product_id !== null && d.size_cents !== null) parts.push(`${t(productName(d.product_id))} ${formatSize(d.size_cents)}`);
  if (d.amount_cents !== null) parts.push(formatCents(d.amount_cents));
  if (d.acc !== null) parts.push(d.acc);
  if (d.kind === "agreement" && d.version) parts.push(t("version {v}", { v: versionLabel(d.version) }));
  return <span>{parts.join(" · ")}</span>;
}

function DocumentList({ docs }: { docs: Documents }) {
  const t = useT();
  const groups: { title: string; kinds: DocumentKind[]; empty: string }[] = [
    { title: t("Certificates"), kinds: CERTIFICATES, empty: t("Pass a stage, open a funded account or receive a payout and its certificate appears here.") },
    { title: t("Agreements"), kinds: ["agreement"], empty: t("Your signed funded agreements appear here.") },
    { title: t("Invoices"), kinds: ["invoice"], empty: t("Each paid order's invoice appears here.") },
  ];
  return (
    <div className="page">
      <h1>{t("Documents")}</h1>
      <p className="lead">{t("Your certificates, signed agreements and invoices. Open one to print it or save it as a PDF. Anyone can check a certificate by its code.")}</p>
      {groups.map((g) => {
        const shown = docs.documents.filter((d) => g.kinds.includes(d.kind));
        return (
          <section key={g.title} className="doc-group" aria-label={g.title}>
            <h2>{g.title}</h2>
            {shown.length === 0 ? (
              <p className="muted">{g.empty}</p>
            ) : (
              <div className="cert-grid">
                {shown.map((d) => (
                  <Link key={`${d.kind}-${d.ref}`} className="cert-tile" href={documentHref(d)}>
                    <span className="cert-kind">
                      <Icon kind={d.kind} /> {t(KIND[d.kind])}
                    </span>
                    <Summary d={d} />
                    <span className="muted">
                      {formatDate(d.at)} · {d.ref}
                    </span>
                  </Link>
                ))}
              </div>
            )}
          </section>
        );
      })}
    </div>
  );
}

export function DocumentsPage() {
  const t = useT();
  const me = useMe();
  const { found, error } = useDocuments(me.status === "ready");
  return (
    <Gate title={t("Documents")} back="/documents" me={me}>
      {() => (error !== null ? <Problem error={error} /> : found === null ? <Loading /> : <DocumentList docs={found} />)}
    </Gate>
  );
}

/** The words a certificate states, as the certificate and its check page show them. */
function Statement({ kind, stage, product, size, amount }: { kind: "pass" | "funded" | "payout"; stage: string | null; product: string | null; size: number | null; amount: number | null }) {
  const t = useT();
  const what = product !== null && size !== null ? `${t(productName(product))} ${formatSize(size)}` : "";
  if (kind === "pass") return <>{t("has passed {stage} of the {what} evaluation", { stage: <strong>{t(STAGE[stage ?? ""] ?? stage ?? "")}</strong>, what })}</>;
  if (kind === "funded") return <>{t("trades a funded {what} account", { what: <strong>{what}</strong> })}</>;
  return <>{t("has received a payout of {amount}", { amount: <strong>{formatCents(amount ?? 0)}</strong> })}</>;
}

function CertificateView({ docs, refId }: { docs: Documents; refId: string }) {
  const t = useT();
  const d = docs.documents.find((x) => x.ref === refId && CERTIFICATES.includes(x.kind));
  if (d === undefined) return <Notice tone="error">{t("No such certificate.")}</Notice>;
  const kind = d.kind as "pass" | "funded" | "payout";
  return (
    <div className="page printable">
      <div className="print-actions">
        <Link href="/documents">{t("All documents")}</Link>
        <Button variant="secondary" onClick={() => { window.print(); }}>
          {t("Print or save as PDF")}
        </Button>
      </div>
      <article className={`certificate certificate-${kind}`} aria-labelledby="cert-title">
        <div className="certificate-frame">
          <img src="/brand/logo.svg" alt="" className="certificate-logo" />
          <p className="certificate-kicker">{t(KIND[kind])}</p>
          <p className="certificate-presented">{t("This certifies that")}</p>
          <h1 id="cert-title">{docs.holder}</h1>
          <p className="certificate-line">
            <Statement kind={kind} stage={d.stage} product={d.product_id} size={d.size_cents} amount={d.amount_cents} />
          </p>
          <dl className="certificate-facts">
            <div>
              <dt>{t("Date")}</dt>
              <dd>{formatDate(d.at)}</dd>
            </div>
            {d.acc !== null ? (
              <div>
                <dt>{t("Account")}</dt>
                <dd>{d.acc}</dd>
              </div>
            ) : null}
            <div>
              <dt>{t("Reference")}</dt>
              <dd>{d.ref}</dd>
            </div>
          </dl>
          {d.code !== null ? (
            <div className="certificate-check">
              <img src={`/api/verify/${d.code}/qr.svg`} alt={t("QR code of this certificate's check page")} width="112" height="112" />
              <p>
                {t("Check this certificate at")}
                <br />
                <a href={verifyUrl(d.code)}>{verifyUrl(d.code)}</a>
                <br />
                <span className="muted">{t("Code {code}", { code: d.code })}</span>
              </p>
            </div>
          ) : (
            <p className="muted certificate-check">{t("This copy has no check code: the site's documents key is not set.")}</p>
          )}
          <p className="certificate-note muted">{t("Trading on this platform is simulated. Nothing here is investment advice.")}</p>
        </div>
      </article>
    </div>
  );
}

export function DocumentPage({ refId }: { refId: string }) {
  const t = useT();
  const me = useMe();
  const { found, error } = useDocuments(me.status === "ready");
  return (
    <Gate title={t("Certificate")} back={`/documents/${refId}`} me={me}>
      {() => (error !== null ? <Problem error={error} /> : found === null ? <Loading /> : <CertificateView docs={found} refId={refId} />)}
    </Gate>
  );
}

interface Contract {
  contract: string;
  template?: string;
  sha256: string;
  draft: boolean;
  body: string;
  created_at: number;
}

/** The signed agreement as a text file to keep (D-15.74): a short header,
then the text exactly as signed; the fingerprint is of that text alone. */
export function agreementFile(c: { contract: string; template?: string; sha256: string; body: string }, holder: string, onb: string, signedAt: string): { name: string; text: string } {
  const header = [
    `Funded agreement ${c.contract}${c.template ? ` (${c.template})` : ""}`,
    `Signed by ${holder} on ${signedAt}, onboarding ${onb}.`,
    `SHA-256 of the signed text below: ${c.sha256}`,
    "",
    "-".repeat(72),
    "",
  ].join("\n");
  return { name: `${onb}-${c.template ?? c.contract}.txt`, text: header + c.body };
}

function AgreementView({ docs, onb }: { docs: Documents; onb: string }) {
  const t = useT();
  const api = useApi();
  const [contract, setContract] = useState<Contract | null>(null);
  const [error, setError] = useState<unknown>(null);
  const d = docs.documents.find((x) => x.kind === "agreement" && x.ref === onb);
  useEffect(() => {
    if (d === undefined) return;
    let live = true;
    api.get<Contract>(`/me/onboardings/${onb}/contract`).then(
      (c) => {
        if (live) setContract(c);
      },
      (e: unknown) => {
        if (live) setError(e);
      },
    );
    return () => {
      live = false;
    };
  }, [api, onb, d]);
  if (d === undefined) return <Notice tone="error">{t("No such agreement.")}</Notice>;
  if (error !== null) return <Problem error={error} />;
  if (contract === null) return <Loading label={t("Loading the agreement")} />;
  return (
    <div className="page printable">
      <div className="print-actions">
        <Link href="/documents">{t("All documents")}</Link>
        <Button variant="secondary" onClick={() => { window.print(); }}>
          {t("Print or save as PDF")}
        </Button>
        <Button
          variant="secondary"
          onClick={() => {
            const file = agreementFile(contract, docs.holder, onb, formatDate(d.at));
            const link = document.createElement("a");
            link.href = URL.createObjectURL(new Blob([file.text], { type: "text/plain;charset=utf-8" }));
            link.download = file.name;
            link.click();
            URL.revokeObjectURL(link.href);
          }}
        >
          {t("Download the text")}
        </Button>
      </div>
      <article className="agreement" aria-labelledby="agreement-title">
        <h1 id="agreement-title">{t("Funded agreement")}</h1>
        <p className="muted">
          {t("Signed by {holder} on {date}. Agreement {contract}, onboarding {onb}.", { holder: docs.holder, date: formatDate(d.at), contract: contract.contract, onb })}
          {contract.template ? ` ${t("Template {template}.", { template: contract.template })}` : ""}
        </p>
        {/* the text as signed: shown as written, never translated */}
        <pre className="agreement-body">{contract.body}</pre>
        <p className="muted agreement-hash">{t("Fingerprint of the signed text (SHA-256): {hash}", { hash: contract.sha256 })}</p>
      </article>
    </div>
  );
}

export function AgreementPage({ onb }: { onb: string }) {
  const t = useT();
  const me = useMe();
  const { found, error } = useDocuments(me.status === "ready");
  return (
    <Gate title={t("Funded agreement")} back={`/documents/agreement/${onb}`} me={me}>
      {() => (error !== null ? <Problem error={error} /> : found === null ? <Loading /> : <AgreementView docs={found} onb={onb} />)}
    </Gate>
  );
}

/** The public check of a certificate (no sign-in): what it certifies, to
whom and when, as the firm's records stand now. */
export function VerifyPage({ code }: { code: string }) {
  const t = useT();
  const api = useApi();
  const [result, setResult] = useState<Verified | "missing" | null>(null);
  useEffect(() => {
    let live = true;
    api.get<Verified>(`/verify/${encodeURIComponent(code)}`).then(
      (v) => {
        if (live) setResult(v);
      },
      () => {
        if (live) setResult("missing");
      },
    );
    return () => {
      live = false;
    };
  }, [api, code]);
  if (result === null) return <Loading label={t("Checking the certificate")} />;
  return (
    <div className="page narrow">
      <h1>{t("Certificate check")}</h1>
      {result === "missing" ? (
        <Card>
          <p className="verify-result verify-bad">
            <ShieldX aria-hidden="true" /> {t("No valid certificate has this code. Check that it was typed exactly as printed.")}
          </p>
          <p className="muted">{t("Code {code}", { code })}</p>
        </Card>
      ) : (
        <Card>
          <p className="verify-result verify-good">
            <ShieldCheck aria-hidden="true" /> {t("Genuine: issued by this firm and valid today.")}
          </p>
          <p className="certificate-line">
            <strong>{result.holder}</strong>{" "}
            <Statement kind={result.kind} stage={result.stage} product={result.product_id} size={result.size_cents} amount={result.amount_cents} />
          </p>
          <p className="muted">
            {t(KIND[result.kind])} · {formatDate(result.at)} · {result.code}
          </p>
        </Card>
      )}
    </div>
  );
}
