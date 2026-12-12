import { useEffect, useState } from "react";
import { useApi } from "../api/ApiProvider";
import { choose, hasPending, keepPending, storedChoice, storedDays, type Choice } from "../lib/tracking";
import { useT } from "./Language";
import { Button } from "./ui";

const DEFAULT_DAYS = 180; // the policy's default, while the engine cannot say

/** The consent banner before the portal keeps where a visit came from
(owner decision 12 Dec 2026, "Banner, tags and codes"; D-15.58). Asked
only when this page has something to keep (link tags, another site that
sent the visitor, a referral code), the visitor has no choice in force and
the engine says this visitor is asked (EU and UK, by the proxy's country).
If the engine cannot be reached the visitor is asked, so nothing is kept
without a yes. Allow and Decline are the same size and equally easy. Once a
choice is made, the footer's "Tracking choices" opens the banner again to
change it. */
export function TrackingConsent({ now = Date.now }: { now?: () => number }) {
  const t = useT();
  const api = useApi();
  const [open, setOpen] = useState(false);
  const [days, setDays] = useState(DEFAULT_DAYS);
  const [chosen, setChosen] = useState<Choice | null>(() => storedChoice(now()));
  useEffect(() => {
    if (!hasPending()) return;
    let live = true;
    api.get<{ ask: boolean; remember_days: number }>("/site/tracking").then(
      (r) => {
        if (!live) return;
        if (!r.ask) {
          keepPending();
          return;
        }
        setDays(r.remember_days);
        setOpen(true);
      },
      () => {
        if (live) setOpen(true);
      },
    );
    return () => {
      live = false;
    };
  }, [api]);
  const pick = (choice: Choice) => {
    const at = now();
    choose(choice, at, storedDays(at) ?? days);
    setChosen(choice);
    setOpen(false);
  };
  const reopen = () => {
    setOpen(true);
  };
  return (
    <>
      {chosen === null ? null : (
        <button type="button" className="link-button" onClick={reopen}>
          {t("Tracking choices")}
        </button>
      )}
      {open ? (
        <div className="consent-banner" role="region" aria-label={t("Tracking choices")}>
          <p>
            {t(
              "May we note how you found us? If you allow it, this browser keeps the campaign tags of the link you followed, the site that sent you and any referral code for this visit, so we can see which partners and campaigns bring traders. Nothing is kept unless you allow it, and your choice changes nothing else on the site.",
            )}
          </p>
          {chosen === null ? null : (
            <p className="muted">{t("Your current choice: {choice}.", { choice: chosen === "allow" ? t("Allow") : t("Decline") })}</p>
          )}
          <Button variant="secondary" onClick={() => {
            pick("allow");
          }}>
            {t("Allow")}
          </Button>{" "}
          <Button variant="secondary" onClick={() => {
            pick("decline");
          }}>
            {t("Decline")}
          </Button>
        </div>
      ) : null}
    </>
  );
}
