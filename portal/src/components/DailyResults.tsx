import { ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useApi } from "../api/ApiProvider";
import type { DailyResults as Results, LiveAccount } from "../api/types";
import { monthKey, monthOf, shiftMonth, weeks, type Month } from "../lib/calendar";
import { formatCents, formatLots } from "../lib/money";
import { useT } from "./Language";
import { Tile } from "./StatTile";
import { Button, Card } from "./ui";

/** Rows the daily summary shows before "Show all". */
export const SUMMARY_ROWS = 10;

type Day = Results["days"][number];

const tone = (c: number): "up" | "down" | undefined => (c > 0 ? "up" : c < 0 ? "down" : undefined);
const toneClass = (c: number): string | undefined => (c > 0 ? "tone-up" : c < 0 ? "tone-down" : undefined);

/** Weekday names, Monday first, in the browser's language (5 Jan 2026 is a Monday). */
function weekdayNames(): { short: string; long: string }[] {
  const short = new Intl.DateTimeFormat(undefined, { weekday: "short", timeZone: "UTC" });
  const long = new Intl.DateTimeFormat(undefined, { weekday: "long", timeZone: "UTC" });
  return Array.from({ length: 7 }, (_, i) => {
    const at = Date.UTC(2026, 0, 5 + i);
    return { short: short.format(at), long: long.format(at) };
  });
}

function monthName(at: Month): string {
  return new Intl.DateTimeFormat(undefined, { month: "long", year: "numeric", timeZone: "UTC" }).format(Date.UTC(at.year, at.month - 1, 1));
}

function Statistics({ stats }: { stats: Results["stats"] }) {
  const t = useT();
  const none = t("None");
  return (
    <div className="stat-grid" role="group" aria-label={t("Account statistics")}>
      <Tile label={t("Trades")} value={stats.trades.toLocaleString("en-US")} />
      <Tile label={t("Lots")} value={formatLots(stats.lots)} />
      <Tile label={t("Win rate")} value={stats.win_rate_percent === null ? none : `${stats.win_rate_percent} %`} />
      <Tile label={t("Average profit")} value={stats.wins === 0 ? none : formatCents(stats.avg_profit_cents)} tone={stats.wins === 0 ? undefined : "up"} />
      <Tile label={t("Average loss")} value={stats.losses === 0 ? none : formatCents(stats.avg_loss_cents)} tone={stats.losses === 0 ? undefined : "down"} />
      <Tile label={t("Reward to risk")} value={stats.wins === 0 ? none : (stats.reward_to_risk ?? none)} hint={t("Average profit divided by average loss")} />
      <Tile label={t("Profit factor")} value={stats.profit_factor ?? none} hint={t("Total won divided by total lost")} />
      <Tile label={t("Expectancy")} value={formatCents(stats.expectancy_cents)} tone={tone(stats.expectancy_cents)} hint={t("Average result per trade")} />
    </div>
  );
}

function Summary({ days }: { days: Day[] }) {
  const t = useT();
  const [all, setAll] = useState(false);
  const newest = [...days].reverse();
  const shown = all ? newest : newest.slice(0, SUMMARY_ROWS);
  return (
    <Card
      title={t("Daily summary")}
      actions={
        days.length > SUMMARY_ROWS ? (
          <Button variant="quiet" onClick={() => { setAll(!all); }}>
            {all ? t("Show the last {count} days", { count: SUMMARY_ROWS }) : t("Show all {count} days", { count: days.length })}
          </Button>
        ) : undefined
      }
    >
      <div className="table-wrap">
        <table>
          <caption className="visually-hidden">{t("Daily summary")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("Date")}</th>
              <th scope="col">{t("Trades")}</th>
              <th scope="col">{t("Lots")}</th>
              <th scope="col">{t("Result")}</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((d) => (
              <tr key={d.day}>
                <th scope="row">{d.date}</th>
                <td>{d.trades}</td>
                <td>{formatLots(d.lots)}</td>
                <td className={toneClass(d.result_cents)}>{formatCents(d.result_cents)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function Calendar({ days }: { days: Day[] }) {
  const t = useT();
  const byDate = useMemo(() => new Map(days.map((d) => [d.date, d])), [days]);
  const oldest = days.at(0);
  const newest = days.at(-1);
  const first = oldest === undefined ? null : monthOf(oldest.date);
  const last = newest === undefined ? null : monthOf(newest.date);
  const [shown, setShown] = useState<Month | null>(last);
  const at = shown ?? last;
  if (at === null || first === null || last === null) return null;
  const names = weekdayNames();
  const total = days.filter((d) => monthKey(monthOf(d.date)) === monthKey(at)).reduce((sum, d) => sum + d.result_cents, 0);
  return (
    <Card title={t("Calendar")}>
      <div className="calendar-nav">
        <Button variant="quiet" aria-label={t("Previous month")} disabled={monthKey(at) <= monthKey(first)} onClick={() => { setShown(shiftMonth(at, -1)); }}>
          <ChevronLeft aria-hidden="true" />
        </Button>
        <p className="calendar-month">
          <strong>{monthName(at)}</strong> <span className={toneClass(total)}>{formatCents(total)}</span>
        </p>
        <Button variant="quiet" aria-label={t("Next month")} disabled={monthKey(at) >= monthKey(last)} onClick={() => { setShown(shiftMonth(at, 1)); }}>
          <ChevronRight aria-hidden="true" />
        </Button>
      </div>
      <div className="table-wrap">
        <table className="calendar">
          <caption className="visually-hidden">{t("Daily results in {month}", { month: monthName(at) })}</caption>
          <thead>
            <tr>
              {names.map((n) => (
                <th key={n.long} scope="col" abbr={n.long}>
                  {n.short}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {weeks(at).map((week) => (
              <tr key={week.find((d) => d !== null) ?? ""}>
                {week.map((date, i) => {
                  if (date === null) return <td key={`blank-${i.toString()}`} className="calendar-blank" />;
                  const d = byDate.get(date);
                  return (
                    <td key={date} className={d === undefined ? "calendar-day" : `calendar-day calendar-${tone(d.result_cents) ?? "even"}`}>
                      <span className="calendar-date">{Number(date.slice(8))}</span>
                      {d !== undefined && (
                        <>
                          <strong>{formatCents(d.result_cents)}</strong>
                          <span className="muted">{d.trades === 1 ? t("1 trade") : t("{count} trades", { count: d.trades })}</span>
                        </>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

/**
 * Statistics tiles, a daily summary and a month calendar of daily results
 * (D-15.67), as FTMO's account page shows them. A day is the trading day
 * from 17:00 New York, named by the date it closes on; its result is the
 * engine's own daily figure, the one the daily loss rule reads. Fetched
 * again whenever the balance moves. Shows nothing on an error, and a short
 * line before the first trading day.
 */
export function DailyResults({ acc, account }: { acc: string; account: LiveAccount }) {
  const t = useT();
  const api = useApi();
  const [found, setFound] = useState<Results | null>(null);
  const [failed, setFailed] = useState(false);
  const balance = account.balance_cents;
  useEffect(() => {
    let live = true;
    api.get<Results>(`/accounts/${acc}/days`).then(
      (data) => {
        if (live) {
          setFound(data);
          setFailed(false);
        }
      },
      () => {
        if (live) setFailed(true);
      },
    );
    return () => {
      live = false;
    };
  }, [api, acc, balance]);
  if (failed || found === null) return null;
  return (
    <section className="daily-results" aria-labelledby="daily-results-title">
      <h2 id="daily-results-title">{t("Statistics")}</h2>
      {found.stats.trades > 0 && <Statistics stats={found.stats} />}
      {found.days.length === 0 ? (
        <p className="muted">{t("No trading days yet. Your daily results appear here after your first trade.")}</p>
      ) : (
        <div className="daily-grid">
          <Summary days={found.days} />
          <Calendar days={found.days} />
        </div>
      )}
    </section>
  );
}
