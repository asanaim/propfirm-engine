import { useMe } from "../api/ApiProvider";
import { useAuth } from "../auth/AuthProvider";
import { Button, Card, Loading, Notice } from "../components/ui";
import { formatCents, formatDate, formatSize } from "../lib/money";
import { Link } from "../router";
import { useT } from "../components/Language";
import { tk } from "../lib/i18n";

const STAGES: Record<string, string> = { s1: tk("Stage 1"), s2: tk("Stage 2"), funded: tk("Funded") };
const ORDER_STATUS: Record<string, string> = {
  pending: tk("Awaiting payment"),
  paid: tk("Paid"),
  provisioned: tk("Account open"),
  failed: tk("Failed"),
};

export function AccountsPage() {
  const t = useT();
  const auth = useAuth();
  const me = useMe();
  if (me.status === "loading") return <Loading />;
  if (me.status === "anonymous") {
    return (
      <div className="page">
        <h1>{t("Accounts")}</h1>
        <Button onClick={() => void auth.signIn("/accounts")}>{t("Sign in to see your accounts")}</Button>
      </div>
    );
  }
  if (me.status === "unregistered") {
    return (
      <div className="page">
        <h1>{t("Accounts")}</h1>
        <Notice>{t("Create your trader profile first on the {link}.", { link: <Link href="/">{t("overview")}</Link> })}</Notice>
      </div>
    );
  }
  if (me.status === "error") return <Notice tone="error">{me.error}</Notice>;
  const { accounts, orders } = me.me;
  return (
    <div className="page">
      <h1>{t("Accounts")}</h1>
      {accounts.length === 0 ? (
        <Card>
          <p>{t("You have no trading accounts yet.")}</p>
          <Link className="button button-primary" href="/shop">
            {t("Choose a challenge")}
          </Link>
        </Card>
      ) : (
        <div className="table-wrap">
          <table>
            <caption className="visually-hidden">{t("Your trading accounts")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("Account")}</th>
                <th scope="col">{t("Product")}</th>
                <th scope="col">{t("Size")}</th>
                <th scope="col">{t("Stage")}</th>
                <th scope="col">{t("Opened")}</th>
              </tr>
            </thead>
            <tbody>
              {accounts.map((a) => (
                <tr key={a.acc}>
                  <th scope="row">
                    <Link href={`/accounts/${a.acc}`}>{a.acc}</Link>
                  </th>
                  <td>{a.product_id}</td>
                  <td>{formatSize(a.size_cents)}</td>
                  <td>{t(STAGES[a.stage] ?? a.stage)}</td>
                  <td>{formatDate(a.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {orders.length > 0 && (
        <>
          <h2>{t("Orders")}</h2>
          <div className="table-wrap">
            <table>
              <caption className="visually-hidden">{t("Your orders")}</caption>
              <thead>
                <tr>
                  <th scope="col">{t("Order")}</th>
                  <th scope="col">{t("Product")}</th>
                  <th scope="col">{t("Price")}</th>
                  <th scope="col">{t("Status")}</th>
                  <th scope="col">{t("Date")}</th>
                </tr>
              </thead>
              <tbody>
                {orders.map((o) => (
                  <tr key={o.ord}>
                    <th scope="row">{o.ord}</th>
                    <td>
                      {formatSize(o.size_cents)} {o.product_id}
                    </td>
                    <td>{formatCents(o.price_cents)}</td>
                    <td>{ORDER_STATUS[o.status] ?? o.status}</td>
                    <td>{formatDate(o.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
