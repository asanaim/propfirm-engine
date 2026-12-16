import { expect, it } from "vitest";
import { i18nProvider } from "./i18n";

it("words empty lists in the Office's voice and keeps react-admin's other words", () => {
  expect(i18nProvider.translate("ra.page.empty", { name: "Setting changes" })).toBe("Nothing here yet.");
  expect(i18nProvider.translate("ra.navigation.no_filtered_results", { name: "Payouts" })).toBe("Nothing matches these filters.");
  expect(i18nProvider.translate("ra.action.save")).toBe("Save");
});
