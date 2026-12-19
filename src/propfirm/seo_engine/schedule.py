"""When each job runs (M0): every few minutes (M2's watch), hourly, daily,
weekly or monthly slots in UTC.

A schedule names a slot; `slot_start(ms)` is the start of the latest slot
at or before `ms`. The runner enqueues one job per slot, keyed by the slot
(`key`), so a restart, a second worker or a repeated tick never runs a slot
twice, and a slot missed while the engine was down runs once when it comes
back (the latest one only, never a backlog). Pure functions of the time
they are given: no clock is read here.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

Kind = Literal["every", "hourly", "daily", "weekly", "monthly"]


def _dt(ms: int) -> datetime:
    return datetime.fromtimestamp(ms // 1000, tz=UTC) + timedelta(milliseconds=ms % 1000)


def _ms(dt: datetime) -> int:
    return int(dt.timestamp()) * 1000 + dt.microsecond // 1000


@dataclass(frozen=True, slots=True)
class Schedule:
    kind: Kind
    minute: int = 0
    hour: int = 0
    weekday: int = 0  # Monday 0 .. Sunday 6
    day: int = 1  # 1 .. 28, so every month has the day
    every: int = 15  # minutes, for kind "every": a divisor of 60

    def __post_init__(self) -> None:
        if not 0 <= self.minute <= 59 or not 0 <= self.hour <= 23:
            raise ValueError("minute must be 0..59 and hour 0..23")
        if not 0 <= self.weekday <= 6:
            raise ValueError("weekday must be 0 (Monday) .. 6 (Sunday)")
        if not 1 <= self.day <= 28:
            raise ValueError("day must be 1..28")
        if not 1 <= self.every <= 60 or 60 % self.every:
            raise ValueError("every must be a whole number of minutes that divides 60")

    def slot_start(self, ms: int) -> int:
        now = _dt(ms)
        if self.kind == "every":
            step = self.every * 60_000
            return ms - ms % step
        if self.kind == "hourly":
            at = now.replace(minute=self.minute, second=0, microsecond=0)
            if at > now:
                at -= timedelta(hours=1)
        elif self.kind == "daily":
            at = now.replace(hour=self.hour, minute=self.minute, second=0, microsecond=0)
            if at > now:
                at -= timedelta(days=1)
        elif self.kind == "weekly":
            at = now.replace(hour=self.hour, minute=self.minute, second=0, microsecond=0)
            at -= timedelta(days=(at.weekday() - self.weekday) % 7)
            if at > now:
                at -= timedelta(days=7)
        else:
            at = now.replace(
                day=self.day, hour=self.hour, minute=self.minute, second=0, microsecond=0
            )
            if at > now:
                month = at.month - 1 or 12
                at = at.replace(year=at.year - (at.month == 1), month=month)
        return _ms(at)

    def key(self, job: str, ms: int) -> str:
        """The slot's idempotency key, as `gsc_daily:2026-12-17T06:00Z`."""
        return f"{job}:{_dt(self.slot_start(ms)).strftime('%Y-%m-%dT%H:%MZ')}"


def day_of(ms: int) -> str:
    return _dt(ms).strftime("%Y-%m-%d")


def month_of(ms: int) -> str:
    return _dt(ms).strftime("%Y-%m")


def next_day(ms: int) -> int:
    d = _dt(ms).replace(hour=0, minute=0, second=0, microsecond=0)
    return _ms(d + timedelta(days=1))


def next_month(ms: int) -> int:
    d = _dt(ms).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if d.month == 12:
        return _ms(d.replace(year=d.year + 1, month=1))
    return _ms(d.replace(month=d.month + 1))
