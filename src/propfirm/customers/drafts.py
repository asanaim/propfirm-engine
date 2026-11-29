"""Newsletter drafts written from the firm's records (D-15.9; D-15.2).

A draft is text for the campaign form, never a campaign: a person edits
it, proposes it, and a second person approves it before anything is sent
(rule AC00). Two drafts:

- the restricted news of a week (Monday to Sunday, UTC): every release on
  the firm's calendar files with its time, currency, title, the symbols
  it blocks and the window, and releases whose time is not set yet;
- the market summary of a past week: its restricted releases, with
  sections a person writes. A section still to write is marked
  `[[like this]]`, and a campaign that still holds one is refused, so a
  skeleton is never sent.

Prices are not quoted: the firm's licensed prices may not be passed on
(CLAUDE.md, data licensing), so the words about the market are a
person's own.
"""

import datetime as dt
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from propfirm.market.symbols import SymbolSpec
from propfirm.rules.calendar import Calendar
from propfirm.rules.news import affected_symbols

DAY_MS = 86_400_000
WEEK_MS = 7 * DAY_MS
PLACEHOLDER = "[["


@dataclass(frozen=True, slots=True)
class Draft:
    subject: str
    body: str


def week_start(day: dt.date) -> int:
    """The Monday 00:00 UTC of `day`'s week, in ms."""
    monday = day - dt.timedelta(days=day.weekday())
    return int(dt.datetime(monday.year, monday.month, monday.day, tzinfo=dt.UTC).timestamp() * 1000)


def _date(ms: int) -> dt.datetime:
    return dt.datetime.fromtimestamp(ms / 1000, tz=dt.UTC)


def _clock(ms: int) -> str:
    return _date(ms).strftime("%H:%M")


def _day(ms: int) -> str:
    d = _date(ms)
    return f"{d.strftime('%A')} {d.day} {d.strftime('%b')}"


def _week_name(start: int) -> str:
    d = _date(start)
    return f"{d.day} {d.strftime('%b %Y')}"


def _releases(
    calendars: Iterable[Calendar],
    titles: dict[str, str],
    symbols: Sequence[SymbolSpec],
    start: int,
    end: int,
) -> list[str]:
    """One block of lines per release in [start, end), by day."""
    events = sorted(
        (e for c in calendars for e in c.events if start <= e.event.ts < end),
        key=lambda e: (e.event.ts, e.event.event_id),
    )
    lines: list[str] = []
    day = None
    for e in events:
        if _day(e.event.ts) != day:
            day = _day(e.event.ts)
            lines += ["", day]
        ev = e.event
        affected = sorted(affected_symbols(ev, symbols))
        title = titles.get(ev.event_id) or e.title
        lines.append(f"  {_clock(ev.ts)} UTC  {ev.currency or 'Oil'}  {title}")
        if affected:
            lines.append(
                f"    {', '.join(affected)}: {_clock(ev.ts - ev.before_ms)} "
                f"to {_clock(ev.ts + ev.after_ms)} UTC"
            )
    return lines


def news_week(
    calendars: Iterable[Calendar],
    titles: dict[str, str],
    symbols: Sequence[SymbolSpec],
    start: int,
) -> Draft:
    """The restricted releases of the week starting `start` (a Monday)."""
    cals = tuple(calendars)
    end = start + WEEK_MS
    found = _releases(cals, titles, symbols, start, end)
    first, last = _date(start).date(), _date(end - 1).date()
    later = [
        u for c in cals for u in c.unscheduled if first.isoformat() <= u.date <= last.isoformat()
    ]
    body = [
        "Hello,",
        "",
        "These releases are restricted on funded accounts in the week of",
        f"{_week_name(start)}. In each window a funded account opens and closes no",
        "trade on the symbols named; its pending orders on them are cancelled when",
        "the window opens, and a stop loss, take profit or trailing stop that fills",
        "inside the window ends the account. Evaluations are not restricted.",
    ]
    body += found or ["", "No release is restricted this week."]
    if later:
        body += ["", "Time not set yet (the calendar on the site shows it once known):"]
        body += [f"  {u.date}  {u.currency}  {u.title}" for u in later]
    body += [
        "",
        "Times are UTC. The calendar on our site always has the current list.",
    ]
    return Draft(f"Restricted news, week of {_week_name(start)}", "\n".join(body))


def market_week(
    calendars: Iterable[Calendar],
    titles: dict[str, str],
    symbols: Sequence[SymbolSpec],
    start: int,
) -> Draft:
    """A market summary of the past week starting `start`, for a person to
    finish: the sections marked [[ ]] are theirs to write."""
    found = _releases(calendars, titles, symbols, start, start + WEEK_MS)
    body = [
        "Hello,",
        "",
        "[[Two or three sentences: what set the tone of the week.]]",
        "",
        "Currencies",
        "[[The main currency moves and why, in your own words.]]",
        "",
        "Gold and oil",
        "[[What moved metals and oil.]]",
        "",
        "Crypto",
        "[[Bitcoin and Ether: the week's story.]]",
        "",
        "The week's restricted releases",
    ]
    body += found[1:] if found else ["No release was restricted this week."]
    body += [
        "",
        "Next week",
        "[[What traders should watch; the restricted list follows in its own email.]]",
        "",
        "This summary is for information only and is not investment advice.",
    ]
    return Draft(f"The week in markets, {_week_name(start)}", "\n".join(body))


def unfinished(text: str) -> bool:
    """A section still marked for a person to write."""
    return PLACEHOLDER in text
