import { useEffect, useState } from "react";
import { useApi } from "../api/ApiProvider";
import { Loading, Notice } from "../components/ui";
import { useSitePath, useT } from "../components/Language";
import { tk } from "../lib/i18n";
import type { SiteSection } from "./OverviewPage";

/** The two public pages drawn from one website section each (rule AC07,
D-15.40): address, section. */
export const INFO_PAGES: Record<string, "about" | "payouts"> = {
  "/about": "about",
  "/how-payouts-work": "payouts",
};

/** The About or payouts page: the section as approved, else the site's own
words, both served by /site with every figure filled and translated
there. Shown as plain text, never as HTML. */
export function InfoPage({ section }: { section: "about" | "payouts" }) {
  const t = useT();
  const api = useApi();
  const sitePath = useSitePath();
  const [page, setPage] = useState<SiteSection | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.get<Record<string, SiteSection | undefined>>(sitePath).then(
      (site) => {
        if (!live) return;
        const found = site[section];
        if (found === undefined) setError(tk("This page does not exist."));
        else setPage(found);
      },
      () => {
        if (live) setError(tk("This page could not be loaded."));
      },
    );
    return () => {
      live = false;
    };
  }, [api, section, sitePath]);
  if (error !== null) return <Notice tone="error">{t(error)}</Notice>;
  if (page === null) return <Loading />;
  return (
    <article className="page narrow info-page">
      <h1>{page.fields.heading}</h1>
      {page.fields.lead ? <p className="lead">{page.fields.lead}</p> : null}
      {page.items.map((item, i) => (
        <section key={i}>
          <h2>{item.title}</h2>
          <p>{item.text}</p>
        </section>
      ))}
    </article>
  );
}
