import { formatDateTime } from "../lib/money";
import { useAuth } from "../auth/AuthProvider";
import { Button, Card, Notice } from "../components/ui";
import { useT } from "../components/Language";

export function SecurityPage() {
  const t = useT();
  const auth = useAuth();
  const session = auth.session;
  if (session === null) {
    return (
      <div className="page">
        <h1>{t("Security")}</h1>
        <Button onClick={() => void auth.signIn("/security")}>{t("Sign in")}</Button>
      </div>
    );
  }
  const when = session.authTime === null ? null : formatDateTime(session.authTime);
  return (
    <div className="page narrow">
      <h1>{t("Security")}</h1>
      <Card
        title={t("Two-factor authentication")}
        actions={
          <Button variant="secondary" onClick={() => void auth.setUpAuthenticator("/security")}>
            {t("Set up an authenticator app")}
          </Button>
        }
      >
        <p>
          {t("An authenticator app adds a six-digit code to your sign-in. It is optional for signing in, and required to change your payout wallet or to request a payout.")}
        </p>
        {session.mfa ? (
          <Notice tone="ok">{t("This sign-in used your authenticator code.")}</Notice>
        ) : (
          <Notice>{t("This sign-in used your password only.")}</Notice>
        )}
      </Card>
      <Card title={t("This sign-in")}>
        <dl className="facts">
          <dt>{t("Email")}</dt>
          <dd>{session.email ?? "—"}</dd>
          <dt>{t("Signed in")}</dt>
          <dd>{when ?? "—"}</dd>
        </dl>
      </Card>
    </div>
  );
}
