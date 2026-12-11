import { Alert, Button, Card, CardContent, CardHeader, Stack, Typography } from "@mui/material";
import { useEffect, useState } from "react";
import { ApiError } from "./api";
import { useBackOffice } from "./context";
import { browserPush, PushDenied, type PushBrowser } from "./push";

/** Browser notifications for staff (rule AC12, D-15.43): the bell's own
notifications, also shown by the browser. On by default: once the firm has
switched push on, a browser where the person already allowed the Office's
notifications is turned on without a question; elsewhere `OfficePushInvite`
asks once, because a browser shows nothing until its person clicks Allow.
"Not now", a block and "Turn off" are kept in that browser. */

const BLOCKED = "This browser blocks notifications from the Office. Allow them in the browser's site settings, then try again.";
const TOO_MANY = "Notifications are on in 10 browsers already. Turn them off in one of them first.";
const FAILED = "The change was not saved. Try again.";

/** The invitation across the top of every page, until it is answered. */
export function OfficePushInvite({ browser = browserPush }: { browser?: PushBrowser }) {
  const { api } = useBackOffice();
  const [key, setKey] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    // nothing is fetched where nothing could be shown
    if (!browser.supported() || browser.offHere() || browser.permission() === "denied") return;
    let live = true;
    void api.get<{ key: string | null }>("/staff/push").then(
      (r) => {
        if (!live || r.key === null) return;
        const found = r.key;
        void browser
          .current()
          .catch(() => null)
          .then((here) => {
            if (!live) return;
            if (here !== null) return api.post("/staff/push", here); // keep the record in step
            if (browser.permission() === "granted") {
              return browser.subscribe(found).then((address) => api.post("/staff/push", address));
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
  }, [api, browser]);
  if (key === null) return null;
  const allow = async () => {
    setBusy(true);
    setError(null);
    try {
      const address = await browser.subscribe(key);
      try {
        await api.post("/staff/push", address);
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
      } else setError(FAILED);
    } finally {
      setBusy(false);
    }
  };
  const notNow = () => {
    browser.setOffHere(true);
    setKey(null);
  };
  return (
    <Alert
      severity="info"
      role="region"
      aria-label="Browser notifications"
      sx={{ mt: 2 }}
      action={
        <Stack direction="row" spacing={1}>
          <Button size="small" variant="contained" disabled={busy} onClick={() => void allow()}>
            Allow
          </Button>
          <Button size="small" disabled={busy} onClick={notNow}>
            Not now
          </Button>
        </Stack>
      }
    >
      Notifications are on for your login. Allow them in this browser to see the bell's notifications even when the Office is in the background.
      {error === null ? null : <Typography role="alert" variant="body2">{error}</Typography>}
    </Alert>
  );
}

/** The switch on the profile page: on or off in this browser. */
export function OfficePushSwitch({ browser = browserPush }: { browser?: PushBrowser }) {
  const { api } = useBackOffice();
  const [key, setKey] = useState<string | null>(null);
  const [on, setOn] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    void api.get<{ key: string | null }>("/staff/push").then(
      (r) => {
        if (!live || r.key === null) return;
        const found = r.key;
        const here = browser.supported() ? browser.current().catch(() => null) : Promise.resolve(null);
        void here.then((address) => {
          if (!live) return;
          setKey(found);
          setOn(address !== null);
        });
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api, browser]);
  if (key === null || on === null) return null;
  const header = <CardHeader slotProps={{ title: { component: "h2" } }} title="Browser notifications" />;
  if (!browser.supported()) {
    return (
      <Card>
        {header}
        <CardContent sx={{ pt: 0 }}>
          <Typography variant="body2">This browser cannot show notifications. On some phones, add the Office to your home screen first, then open it from there.</Typography>
        </CardContent>
      </Card>
    );
  }
  const change = async () => {
    setBusy(true);
    setError(null);
    try {
      if (on) {
        const endpoint = await browser.unsubscribe();
        if (endpoint !== null) await api.post("/staff/push/off", { endpoint });
      } else {
        const address = await browser.subscribe(key);
        try {
          await api.post("/staff/push", address);
        } catch (e) {
          await browser.unsubscribe().catch(() => null);
          throw e;
        }
      }
      browser.setOffHere(on);
      setOn(!on);
    } catch (e) {
      if (e instanceof PushDenied) setError(BLOCKED);
      else if (e instanceof ApiError && e.code === "too_many") setError(TOO_MANY);
      else setError(FAILED);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card>
      {header}
      <CardContent sx={{ pt: 0 }}>
        <Typography variant="body2" sx={{ mb: 1.5 }}>
          {on
            ? "This browser shows the bell's notifications, even when the Office is in the background."
            : "Turn on to see the bell's notifications in this browser, even when the Office is in the background."}
        </Typography>
        <Button variant="outlined" disabled={busy} onClick={() => void change()}>
          {on ? "Turn off" : "Turn on"}
        </Button>
        {error === null ? null : (
          <Alert severity="warning" sx={{ mt: 1.5 }}>
            {error}
          </Alert>
        )}
      </CardContent>
    </Card>
  );
}
