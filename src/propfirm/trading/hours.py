"""Trading hours per symbol (build plan step 1, line 4; review D6).

A schedule in New York time, the firm's trading-day zone:

    weekly window   opens on one weekday and minute, closes on another
                    (forex Sunday 17:00 to Friday 17:00)
    daily break     a daily pause inside the window (metals and oil
                    17:00 to 18:00, as the CME Globex session)
    closures        dated holiday closures, [from, to) in ms UTC
    always          open every minute (crypto), closures aside

While a symbol is closed the engine refuses new orders, closes and stop
changes (reason `market_closed`), holds pending orders, stop-losses and
take-profits, and does not apply a price that arrives (a stray tick cannot
fire a stop). A pending order cannot be cancelled either: MetaTrader, the
platform of FTMO and FundedNext, refuses every request on a closed market.
A breach close-out still closes at the last price, as for a frozen symbol.

Minutes are integers: a weekly minute counts from Monday 00:00 (0) to
Sunday 23:59 (10079); a daily minute from 00:00 (0) to 23:59 (1439). Local
time comes from the pinned tzdata, so every machine agrees.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache

from propfirm.journal.codec import added_field
from propfirm.rules.clock import NEW_YORK

WEEK_MINUTES = 7 * 1440
DAY_MINUTES = 1440
_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_WEEK_TIME = re.compile(r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun) ([01][0-9]|2[0-3]):([0-5][0-9])")
_DAY_TIME = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])")
_LOCAL = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2}) ([01][0-9]|2[0-3]):([0-5][0-9])")


def _minute(value: object, name: str, top: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < top:
        raise ValueError(f"{name} must be a whole minute in [0, {top})")


def _within(m: int, start: int, end: int) -> bool:
    """m in [start, end) on a circle (start > end wraps)."""
    return start <= m < end if start < end else (m >= start or m < end)


@dataclass(frozen=True, slots=True)
class TradingHours:
    open_minute: int  # weekly minute the window opens (New York)
    close_minute: int  # weekly minute it closes
    break_start: int | None = None  # daily minute a break starts
    break_end: int | None = None  # daily minute it ends
    always: bool = False  # open every minute (closures aside)
    closures: tuple[tuple[int, int], ...] = ()  # [from, to) ms UTC, sorted
    # Market break rule (build plan step 1; FTMO's funded Standard account):
    # an account bound by it is made flat this many minutes before a closed
    # period of at least `long_break_minutes`; 0: no such rule on this
    # symbol. Added after records existed.
    flat_before_minutes: int = added_field(0)
    long_break_minutes: int = added_field(120)

    def __post_init__(self) -> None:
        _minute(self.open_minute, "open_minute", WEEK_MINUTES)
        _minute(self.close_minute, "close_minute", WEEK_MINUTES)
        if self.open_minute == self.close_minute and not self.always:
            raise ValueError("a weekly window needs different open and close minutes")
        if (self.break_start is None) != (self.break_end is None):
            raise ValueError("a daily break needs a start and an end")
        if self.break_start is not None and self.break_end is not None:
            _minute(self.break_start, "break_start", DAY_MINUTES)
            _minute(self.break_end, "break_end", DAY_MINUTES)
            if self.break_start == self.break_end:
                raise ValueError("a daily break needs different start and end minutes")
        if not isinstance(self.always, bool):
            raise TypeError("always must be a bool")
        for name in ("flat_before_minutes", "long_break_minutes"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be whole minutes >= 0")
        if self.long_break_minutes < 1:
            raise ValueError("long_break_minutes must be at least 1")
        if self.flat_before_minutes > DAY_MINUTES:
            raise ValueError("flat_before_minutes must be at most a day")
        last = -1
        for pair in self.closures:
            if (
                not isinstance(pair, tuple)
                or len(pair) != 2
                or not all(isinstance(v, int) and not isinstance(v, bool) for v in pair)
            ):
                raise ValueError("a closure is (from ms, to ms)")
            start, end = pair
            if not 0 <= start < end or start < last:
                raise ValueError("closures must be non-empty, sorted and apart")
            last = end

    def next_long_break(self, ts: int) -> tuple[int, int] | None:
        """(close, open) in ms UTC of the first closed period that starts
        after `ts` and lasts at least `long_break_minutes`; None when the
        market never closes that long in the next 16 days."""
        if self.always and not self.closures:
            return None
        changes = sorted(c for c in self._changes(ts, 16) if c > ts)
        state = self.is_open(ts)
        close: int | None = None
        for at in changes:
            now = self.is_open(at)
            if now == state:
                continue
            state = now
            if not now:
                close = at
            elif close is not None:
                if at - close >= self.long_break_minutes * 60_000:
                    return close, at
                close = None
        return None

    def next_change(self, ts: int, days: int = 16) -> int | None:
        """The first instant after `ts` (ms UTC) at which the market opens if
        closed at `ts`, or closes if open; None when it does not change in
        the next `days` days (crypto with no closure ahead). For the
        symbols page (D-15.84); no rule reads it."""
        if self.always and not any(end > ts for _, end in self.closures):
            return None
        state = self.is_open(ts)
        for at in sorted(c for c in self._changes(ts, days) if c > ts):
            if self.is_open(at) != state:
                return at
        return None

    def view(self) -> dict[str, object]:
        """The weekly schedule as New York text (D-15.84): `open` and `close`
        like "Sun 17:00", `break` like "17:00-18:00" or None, `always`."""

        def week(m: int) -> str:
            return f"{_DAYS[m // DAY_MINUTES]} {day(m % DAY_MINUTES)}"

        def day(m: int) -> str:
            return f"{m // 60:02d}:{m % 60:02d}"

        pause = (
            None
            if self.break_start is None or self.break_end is None
            else f"{day(self.break_start)}-{day(self.break_end)}"
        )
        return {
            "always": self.always,
            "open": None if self.always else week(self.open_minute),
            "close": None if self.always else week(self.close_minute),
            "break": pause,
        }

    def _changes(self, ts: int, days: int) -> set[int]:
        """Every instant at which the schedule can change in the next
        `days` days: local midnights plus each daily minute the window or
        the break turns at, and every closure's ends."""
        minutes = {0, self.open_minute % DAY_MINUTES, self.close_minute % DAY_MINUTES}
        if self.break_start is not None and self.break_end is not None:
            minutes |= {self.break_start, self.break_end}
        start = datetime.fromtimestamp(ts // 1000, tz=NEW_YORK).date()
        out: set[int] = set()
        for d in range(days + 1):
            day = start + timedelta(days=d)
            for m in minutes:
                local = datetime(day.year, day.month, day.day, m // 60, m % 60, tzinfo=NEW_YORK)
                out.add(int(local.timestamp()) * 1000)
        for a, b in self.closures:
            out |= {a, b}
        return out

    def is_open(self, ts: int) -> bool:
        """Whether trading is open at `ts` (ms UTC)."""
        for start, end in self.closures:
            if start <= ts < end:
                return False
        if self.always:
            return True
        local = datetime.fromtimestamp(ts // 1000, tz=NEW_YORK)
        day = local.hour * 60 + local.minute
        week = local.weekday() * DAY_MINUTES + day
        if not _within(week, self.open_minute, self.close_minute):
            return False
        if self.break_start is not None and self.break_end is not None:
            return not _within(day, self.break_start, self.break_end)
        return True


ALWAYS = TradingHours(0, 1, always=True)


def week_minute(text: str) -> int:
    """'Sun 17:00' as a weekly minute (Monday 00:00 = 0)."""
    found = _WEEK_TIME.fullmatch(text)
    if found is None:
        raise ValueError(f'{text!r} is not a weekday and time like "Sun 17:00"')
    day, hour, minute = found.groups()
    return _DAYS.index(day) * DAY_MINUTES + int(hour) * 60 + int(minute)


def day_minute(text: str) -> int:
    """'17:00' as a daily minute."""
    found = _DAY_TIME.fullmatch(text)
    if found is None:
        raise ValueError(f'{text!r} is not a time like "17:00"')
    return int(found.group(1)) * 60 + int(found.group(2))


def new_york_ms(text: str) -> int:
    """'2026-12-24 17:00' (New York wall time) as ms UTC. A time the clocks
    skip when they go forward is refused, not moved to another instant
    (audit L27, D-15.139)."""
    found = _LOCAL.fullmatch(text)
    if found is None:
        raise ValueError(f'{text!r} is not a date and time like "2026-12-24 17:00"')
    y, mo, d, h, mi = (int(g) for g in found.groups())
    local = datetime(y, mo, d, h, mi, tzinfo=NEW_YORK)
    seconds = int(local.timestamp())
    back = datetime.fromtimestamp(seconds, tz=NEW_YORK)
    if (back.year, back.month, back.day, back.hour, back.minute) != (y, mo, d, h, mi):
        raise ValueError(f"{text!r} does not exist in New York (the clocks go forward)")
    return seconds * 1000


@cache
def _skipped(year: int) -> tuple[int, frozenset[int]]:
    """(weekday, daily minutes) New York skips when its clocks go forward
    in `year`, from the pinned tzdata: (Sunday, 02:00 to 02:59) under the
    rules in force since 2007."""

    def kept(d: int, m: int) -> bool:
        local = datetime(year, 3, d, m // 60, m % 60, tzinfo=NEW_YORK)
        back = datetime.fromtimestamp(int(local.timestamp()), tz=NEW_YORK)
        return (back.day, back.hour * 60 + back.minute) == (d, m)

    for d in range(1, 32):
        missing = frozenset(m for m in range(0, DAY_MINUTES) if not kept(d, m))
        if missing:
            return datetime(year, 3, d, tzinfo=NEW_YORK).weekday(), missing
    return 0, frozenset()


def check_local_times(hours: TradingHours, year: int = 2026) -> None:
    """Refuse a schedule with a daily break minute, or a weekly window
    minute on the day the clocks go forward, that New York skips that day
    (audit L27, D-15.139): `_changes` would build another instant for it
    and the open or close would move by an hour."""
    weekday, missing = _skipped(year)
    if hours.always or not missing:
        return
    for name in ("break_start", "break_end"):
        value = getattr(hours, name)
        if value is not None and value in missing:
            raise ValueError(f"{name} falls in the hour New York skips in March")
    for name in ("open_minute", "close_minute"):
        value = getattr(hours, name)
        if value // DAY_MINUTES == weekday and value % DAY_MINUTES in missing:
            raise ValueError(f"{name} falls in the hour New York skips in March")
