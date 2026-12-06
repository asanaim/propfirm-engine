import { useCallback, useRef, useState } from "react";

/** One request at a time from a screen: a second click while one is in
flight does nothing (a ref, so two clicks in the same tick are caught), and
`busy` disables the buttons meanwhile. */
export function useInFlight(): { busy: boolean; once: <T>(fn: () => Promise<T>) => Promise<T | undefined> } {
  const flying = useRef(false);
  const [busy, setBusy] = useState(false);
  const once = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    if (flying.current) return undefined;
    flying.current = true;
    setBusy(true);
    try {
      return await fn();
    } finally {
      flying.current = false;
      setBusy(false);
    }
  }, []);
  return { busy, once };
}
