import { ApiError, StepUpRequired } from "../api/client";
import { useAuth } from "../auth/AuthProvider";
import { Button, Notice } from "./ui";
import { useT } from "./Language";
import { tk } from "../lib/i18n";

/** An API refusal, in words; a step-up refusal offers the way through. */
export function Problem({ error }: { error: unknown }) {
  const t = useT();
  const auth = useAuth();
  if (error instanceof StepUpRequired) {
    if (error.code === "mfa_required") {
      return (
        <Notice tone="error">
          <p>{t("This needs two-factor authentication. Set up an authenticator app, then confirm it is you.")}</p>
          <Button onClick={() => void auth.setUpAuthenticator()}>{t("Set up authenticator")}</Button>
        </Notice>
      );
    }
    return (
      <Notice tone="error">
        <p>{t("For your security, confirm it is you with your authenticator code.")}</p>
        <Button onClick={() => void auth.stepUp()}>{t("Confirm it is you")}</Button>
      </Notice>
    );
  }
  const message =
    error instanceof ApiError ? t(describe(error)) : error instanceof Error ? error.message : t("Something went wrong.");
  return <Notice tone="error">{message}</Notice>;
}

const MESSAGES: Record<string, string> = {
  refused: tk("We cannot offer our services to you."),
  unknown_code: tk("This discount code is not valid."),
  blocked: tk("Your account is blocked. Please contact support."),
  screening: tk("We cannot complete this request. Please contact support."),
  unknown_product: tk("This product is not available."),
  maintenance: tk("We are doing some maintenance. Purchases and registrations are paused for a short while."),
  registration_closed: tk("Registration is closed for now."),
};

function describe(error: ApiError): string {
  if (error.code === "refused" && error.message.includes("age:")) {
    return tk("You must be at least 18 years old to register.");
  }
  if (error.code !== null && error.code in MESSAGES) return MESSAGES[error.code] ?? error.message;
  if (error.status === 409 && error.message === "already registered") return tk("You are already registered.");
  return error.message;
}
