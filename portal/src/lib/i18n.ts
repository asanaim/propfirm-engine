/** Language manager, portal side (rule AC18, D-15.23). The portal is
written in English; a text is shown through `t("English text")`, which
gives the approved translation of the language chosen, or the English
when there is none, so a missing translation is never a blank.
`scripts/i18n_keys.py` lists every `t("...")` text for the back office's
translators, so the argument is always a plain string literal. */

import { createElement, Fragment, type ReactNode } from "react";

export interface LanguageChoice {
  code: string;
  native: string;
  direction: "ltr" | "rtl";
}

export const ENGLISH: LanguageChoice = { code: "en", native: "English", direction: "ltr" };
export const LANGUAGE_KEY = "portal-language";

/** `t("Sign in")`; `t("{n} open", { n: 3 })` gives text; a placeholder
filled with an element, `t("See {link} for more.", { link: <Link>…</Link> })`,
gives the sentence as nodes, so a sentence with a link stays one text to
translate, its words free to move around the link. */
export interface Translate {
  (key: string, vars?: Record<string, string | number>): string;
  (key: string, vars: Record<string, ReactNode>): ReactNode;
}

const PLACEHOLDER = /\{([a-z_][a-z0-9_]*)\}/g;

/** `t` over a language's translations: the translation or the English,
with `{name}` filled from `vars` (left as written when not given). */
export function translator(texts: Record<string, string>): Translate {
  function t(key: string, vars?: Record<string, string | number>): string;
  function t(key: string, vars: Record<string, ReactNode>): ReactNode;
  function t(key: string, vars?: Record<string, ReactNode>): ReactNode {
    const found = Object.prototype.hasOwnProperty.call(texts, key) ? texts[key] : undefined;
    const text = found ?? key;
    if (vars === undefined) return text;
    const has = (name: string) => Object.prototype.hasOwnProperty.call(vars, name);
    const plain = new Map<string, string>();
    for (const [name, value] of Object.entries(vars)) {
      if (typeof value === "string" || typeof value === "number") plain.set(name, String(value));
    }
    if (plain.size === Object.keys(vars).length) {
      return text.replace(PLACEHOLDER, (whole, name: string) => plain.get(name) ?? whole);
    }
    const out: ReactNode[] = [];
    let last = 0;
    for (const match of text.matchAll(PLACEHOLDER)) {
      const name = match[1] ?? "";
      if (!has(name)) continue;
      if (match.index > last) out.push(text.slice(last, match.index));
      out.push(createElement(Fragment, { key: out.length }, vars[name]));
      last = match.index + match[0].length;
    }
    if (last < text.length) out.push(text.slice(last));
    return out;
  }
  return t;
}

/** The language to show: the trader's earlier choice if still offered,
else the browser's first language that is offered, else English. */
export function pick(offered: LanguageChoice[], stored: string | null, browser: readonly string[]): LanguageChoice {
  const byCode = new Map(offered.map((l) => [l.code, l]));
  const earlier = stored === null ? undefined : byCode.get(stored);
  if (earlier !== undefined) return earlier;
  for (const tag of browser) {
    const found = byCode.get(tag) ?? byCode.get(tag.split("-")[0]?.toLowerCase() ?? "");
    if (found !== undefined) return found;
  }
  return ENGLISH;
}

export function storedLanguage(): string | null {
  try {
    return window.localStorage.getItem(LANGUAGE_KEY);
  } catch {
    return null; // storage blocked: the browser's language decides
  }
}

export function storeLanguage(code: string): void {
  try {
    window.localStorage.setItem(LANGUAGE_KEY, code);
  } catch {
    // not remembered; the choice still applies now
  }
}

/** Mark the page with its language and direction (screen readers, fonts,
right-to-left layout). */
export function applyLanguage(choice: LanguageChoice, root: HTMLElement = document.documentElement): void {
  root.lang = choice.code;
  root.dir = choice.direction === "rtl" ? "rtl" : "ltr";
}

/** Mark an English text for translation where it is defined (a menu label
in a constant), to be shown later through `t(label)`: returns it unchanged,
and `scripts/i18n_keys.py` lists it. */
export function tk(key: string): string {
  return key;
}
