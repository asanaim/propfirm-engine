import { useEffect, useState } from "react";
import { useApi } from "../api/ApiProvider";
import { useAuth } from "../auth/AuthProvider";
import { browserPush, PushDenied, type PushBrowser } from "../lib/push";
import { useT } from "./Language";
import { Button } from "./ui";

/** Browser notifications on by default (rule AC12, D-15.43). Once the firm
has switched push on, a signed-in trader's browser is turned on without a
question where they already allowed the portal's notifications; where the
browser has not asked yet, this asks once, because a browser shows nothing
until its person clicks Allow. "Not now", and a block in the browser, are
respected: nothing is asked again in this browser. */
export function PushInvite({ browser = browserPush }: { browser?: PushBrowser }) {
  const t = useT();
  const api = useApi();
  const auth = useAuth();
  const signedIn = auth.status === "signed_in";
  const [key, setKey] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    // nothing is fetched where nothing could be shown
    if (!signedIn || !browser.supported() || browser.offHere() || browser.permission() === "denied") return;
    let live = true;
    api.get<{ key: string | null }>("/me/push").then(
      (r) => {
        if (!live || r.key === null) return;
        const found = r.key;
        void browser
          .current()
          .catch(() => null)
          .then((here) => {
            if (!live) return;
            if (here !== null) return api.post("/me/push", here); // keep the account's record in step
            if (browser.permission() === "granted") {
              return browser.subscribe(found).then((address) => api.post("/me/push", address));
            }
            setKey(found); // the browser asks only after a click
            return undefined;
          })
          .catch(() => undefined); // tried again on the next visit
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api, browser, signedIn]);
  if (!signedIn || key === null) return null;
  const allow = async () => {
    setBusy(true);
    setError(null);
    try {
      const address = await browser.subscribe(key);
      try {
        await api.post("/me/push", address);
      } catch (e) {
        await browser.unsubscribe().catch(() => null);
        throw e;
      }
      browser.setOffHere(false);
      setKey(null);
    } catch (e) {
      if (e instanceof PushDenied) {
        browser.setOffHere(true);
        setKey(null);
      } else setError(t("The change was not saved. Try again."));
    } finally {
      setBusy(false);
    }
  };
  const notNow = () => {
    browser.setOffHere(true);
    setKey(null);
  };
  return (
    <div className="maintenance-banner" role="region" aria-label={t("Browser notifications")}>
      <p style={{ margin: "0.15rem 0 0.45rem" }}>
        {t("Notifications are on for your account. Allow them in this browser to see an alert when we email you about your accounts, payouts or tickets, and an early warning when an account nears a loss limit.")}
      </p>
      <Button variant="primary" disabled={busy} onClick={() => void allow()}>
        {t("Allow")}
      </Button>{" "}
      <Button variant="secondary" disabled={busy} onClick={notNow}>
        {t("Not now")}
      </Button>
      {error === null ? null : <p role="alert">{error}</p>}
    </div>
  );
}
