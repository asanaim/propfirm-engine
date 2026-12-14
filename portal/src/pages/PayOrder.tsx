import { useState } from "react";
import { useApi } from "../api/ApiProvider";
import type { PlacedOrder } from "../api/types";
import { useT } from "../components/Language";
import { Problem } from "../components/Problem";
import { Button } from "../components/ui";
import { outsideLink, SANDBOX_PAYMENT } from "../lib/links";
import { ManualPayment } from "./ShopPage";

/** The billing page's pay button for one unpaid order (D-15.87): asks the
API where to pay it now, then pays in the sandbox, opens the provider's page,
or shows how to pay by hand. */
export function PayOrder({ ord, onPaid }: { ord: string; onPaid: () => void }) {
  const t = useT();
  const api = useApi();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [manual, setManual] = useState<PlacedOrder | null>(null);
  const pay = async () => {
    setBusy(true);
    setError(null);
    try {
      const found = await api.get<PlacedOrder>(`/me/orders/${ord}/payment`);
      if (SANDBOX_PAYMENT.test(found.pay_url)) {
        await api.post(found.pay_url); // sandbox: completes the payment
        onPaid();
      } else if (found.pay_url === "") {
        setManual(found);
      } else {
        const link = outsideLink(found.pay_url);
        if (link === null) throw new Error(t("The payment page could not be opened."));
        window.location.assign(link);
      }
    } catch (reason) {
      setError(reason);
    } finally {
      setBusy(false);
    }
  };
  if (manual !== null) return <ManualPayment order={manual} />;
  return (
    <>
      <Button busy={busy} onClick={() => void pay()}>
        {t("Pay")}
      </Button>
      {error !== null ? <Problem error={error} /> : null}
    </>
  );
}
