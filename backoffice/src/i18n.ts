import { defaultI18nProvider, type I18nProvider } from "react-admin";

/** react-admin's English, with the empty-list words in the Office's own
voice: its default put a screen's name mid-sentence with capitals ("No
Setting changes yet."), unlike every custom screen ("No codes yet."). */
const WORDS: Record<string, string> = {
  "ra.page.empty": "Nothing here yet.",
  "ra.page.invite": "Add the first one?",
  "ra.navigation.no_results": "Nothing found",
  "ra.navigation.no_filtered_results": "Nothing matches these filters.",
};

export const i18nProvider: I18nProvider = {
  ...defaultI18nProvider,
  translate: (key, options) => WORDS[key] ?? defaultI18nProvider.translate(key, options),
};
