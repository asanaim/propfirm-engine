import { Languages } from "lucide-react";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { useApi } from "../api/ApiProvider";
import {
  applyLanguage,
  ENGLISH,
  type LanguageChoice,
  pick,
  storedLanguage,
  storeLanguage,
  type Translate,
  translator,
} from "../lib/i18n";

interface LanguageState {
  offered: LanguageChoice[];
  current: LanguageChoice;
  choose: (code: string) => void;
  t: Translate;
}

const english = translator({});
const LanguageContext = createContext<LanguageState>({
  offered: [ENGLISH],
  current: ENGLISH,
  choose: () => undefined,
  t: english,
});

/** The languages offered and the one chosen (rule AC18). Until a
translation arrives, or if it cannot be read, the portal shows English. */
export function LanguageProvider({ children }: { children: ReactNode }) {
  const api = useApi();
  const [offered, setOffered] = useState<LanguageChoice[]>([ENGLISH]);
  const [current, setCurrent] = useState<LanguageChoice>(ENGLISH);
  // the translations read, with the language they are for
  const [loaded, setLoaded] = useState<{ code: string; texts: Record<string, string> }>({ code: ENGLISH.code, texts: {} });
  useEffect(() => {
    let live = true;
    api.get<LanguageChoice[]>("/site/languages").then(
      (list) => {
        if (!live || !Array.isArray(list) || list.length === 0) return;
        setOffered(list);
        setCurrent(pick(list, storedLanguage(), navigator.languages.length > 0 ? navigator.languages : [navigator.language]));
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);
  useEffect(() => {
    let live = true;
    applyLanguage(current);
    if (current.code === ENGLISH.code) return;
    api.get<{ texts: Record<string, string> }>(`/site/languages/${encodeURIComponent(current.code)}`).then(
      (found) => {
        if (live) setLoaded({ code: current.code, texts: found.texts });
      },
      () => undefined, // English, rather than a blank
    );
    return () => {
      live = false;
    };
  }, [api, current]);
  const choose = useCallback(
    (code: string) => {
      const next = offered.find((l) => l.code === code);
      if (next === undefined) return;
      storeLanguage(code);
      setCurrent(next);
    },
    [offered],
  );
  // English until the chosen language's translations have arrived
  const texts = loaded.code === current.code ? loaded.texts : null;
  const t = useMemo(() => (texts === null ? english : translator(texts)), [texts]);
  const state = useMemo(() => ({ offered, current, choose, t }), [offered, current, choose, t]);
  return <LanguageContext.Provider value={state}>{children}</LanguageContext.Provider>;
}

export function useLanguage(): LanguageState {
  return useContext(LanguageContext);
}

/** `t` for the language chosen: `const t = useT(); t("Sign in")`. */
export function useT(): Translate {
  return useContext(LanguageContext).t;
}

/** The picker: shown only when a language besides English is offered. */
export function LanguagePicker() {
  const { offered, current, choose, t } = useLanguage();
  if (offered.length < 2) return null;
  return (
    <label className="language-picker">
      <Languages aria-hidden="true" />
      <span className="visually-hidden">{t("Language")}</span>
      <select
        value={current.code}
        onChange={(e) => {
          choose(e.target.value);
        }}
      >
        {offered.map((l) => (
          <option key={l.code} value={l.code} lang={l.code}>
            {l.native}
          </option>
        ))}
      </select>
    </label>
  );
}

/** The path of the approved website sections in the language chosen
(rule AC18): the server translates their words and fills the figures. */
export function useSitePath(): string {
  const { current } = useLanguage();
  return current.code === ENGLISH.code ? "/site" : `/site?lang=${encodeURIComponent(current.code)}`;
}
