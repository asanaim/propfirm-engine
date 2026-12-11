"""Staff browser notifications without a database (rule AC12; D-15.43): the
bell's own notifications go only to the browsers of logins they reach now;
nothing moves while push is off; skipped rows never hold back the rest."""

import asyncio
from typing import Any, cast

from propfirm.customers.webpush import SandboxPushSender
from propfirm.staff.model import Access, Tier
from propfirm.staff.push import OFFICE_PAGE, PAGE, STAFF_LINE, StaffDue, StaffPushes, StaffPushStore
from tests.test_push import Browser, Failing, FixedKeys, _keys

TS = 1_765_000_000_000
PAYOUTS = Access("alice", "directory", Tier.SPECIALIST, frozenset({"payouts"}), sid="STF00000001")
DESK = Access("bob", "directory", Tier.APPRENTICE, frozenset({"support"}), sid="STF00000002")
LEAVER = Access("carol", "none", None)
ROLE_ONLY = Access("dave", "legacy", Tier.ADMIN)  # known only by a sign-in role
WHO = {"alice": PAYOUTS, "bob": DESK, "carol": LEAVER, "dave": ROLE_ONLY}


def _due(browser: Browser, ntf: int, psb: int, subject: str, audience: str, **kw: Any) -> StaffDue:
    base = browser.due("x", "x", "x")
    return StaffDue(
        ntf,
        psb,
        subject,
        audience,
        kw.get("title", "Payout to approve"),
        kw.get("urgent", False),
        base.endpoint,
        base.p256dh,
        base.auth,
        kw.get("attempts", 0),
    )


class FakeStore(StaffPushStore):
    """Serves the rows in pages, as the database does."""

    def __init__(self, rows: list[StaffDue]) -> None:
        super().__init__(cast(Any, None), "staff")
        self.rows = rows
        self.recorded: list[tuple[int, int, str, dict[str, Any]]] = []
        self.pages: list[tuple[int, int]] = []

    async def due(
        self, now: int, after: tuple[int, int] = (0, 0), limit: int = 200
    ) -> list[StaffDue]:
        self.pages.append(after)
        rest = [r for r in self.rows if (r.notification, r.psb) > after]
        return rest[:limit]

    async def record(
        self, notification: int, psb: int, kind: str, ts: int, detail: dict[str, Any]
    ) -> None:
        self.recorded.append((notification, psb, kind, detail))


async def _access(subject: str, at: int) -> Access:
    return WHO[subject]


def _pushes(
    store: FakeStore, sender: Any, subject: str | None = "https://pipridge.test"
) -> StaffPushes:
    return StaffPushes(store, FixedKeys(_keys()), sender, subject, _access)


def test_off_without_a_subject_or_keys() -> None:
    store = FakeStore([_due(Browser(), 1, 1, "alice", "payout.pass")])
    sender = SandboxPushSender()
    off = _pushes(store, sender, None)
    assert asyncio.run(off.advance(TS)) == 0
    assert asyncio.run(off.public_key()) is None
    no_keys = StaffPushes(store, FixedKeys(None), sender, "https://p.test", _access)
    assert asyncio.run(no_keys.advance(TS)) == 0
    assert store.pages == [] and sender.sent == [] and store.recorded == []


def test_only_the_logins_a_notification_reaches_now_get_it() -> None:
    alice, bob, carol = Browser(), Browser(), Browser()
    store = FakeStore(
        [
            _due(alice, 1, 1, "alice", "payout.pass", urgent=True),
            _due(bob, 1, 2, "bob", "payout.pass"),  # no payouts section
            _due(carol, 1, 3, "carol", "payout.pass"),  # left: no access
            _due(Browser(), 1, 4, "dave", "payout.pass"),  # not in the directory
            _due(bob, 2, 2, "bob", "member:STF00000002", title="Your grant ends"),
            _due(alice, 2, 1, "alice", "member:STF00000002"),  # someone else's
        ]
    )
    sender = SandboxPushSender()
    assert asyncio.run(_pushes(store, sender).advance(TS)) == 2
    first, second = sender.sent
    assert alice.read(first.body) == {
        "body": STAFF_LINE,
        "path": OFFICE_PAGE,
        "title": "Payout to approve",
    }
    assert bob.read(second.body)["title"] == "Your grant ends"
    assert first.headers["Urgency"] == "high" and second.headers["Urgency"] == "normal"
    assert [(r[0], r[1], r[2]) for r in store.recorded] == [(1, 1, "sent"), (2, 2, "sent")]


def test_rows_it_skips_never_hold_back_the_rest() -> None:
    bob, alice = Browser(), Browser()
    skipped = [_due(bob, n, 2, "bob", "payout.pass") for n in range(1, PAGE + 1)]
    store = FakeStore([*skipped, _due(alice, PAGE + 1, 1, "alice", "payout.pass")])
    sender = SandboxPushSender()
    assert asyncio.run(_pushes(store, sender).advance(TS)) == 1
    assert store.pages == [(0, 0), (PAGE, 2)]


def test_failures_and_withdrawn_browsers_are_recorded() -> None:
    browser = Browser()
    rows = [_due(browser, 1, 1, "alice", "payout.pass", attempts=1)]
    store = FakeStore(rows)
    assert asyncio.run(_pushes(store, Failing()).advance(TS)) == 0
    assert store.recorded == [
        (1, 1, "failed", {"attempt": 2, "error": "ConnectionError", "sender": "failing"})
    ]
    gone = FakeStore(rows)
    assert asyncio.run(_pushes(gone, SandboxPushSender(status=410)).advance(TS)) == 0
    assert gone.recorded[0][2] == "gone"
