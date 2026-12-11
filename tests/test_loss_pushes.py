"""Early warnings pushed to the browser (build plan section 10, line 7;
D-15.50): the level reached per limit and period, what is due against what
was sent, the watch's switches and its memo, the notice's wording and the
policy's `push` switch."""

import asyncio
import tomllib
from collections.abc import Iterable
from typing import Any

import pytest

from propfirm.customers.loss_pushes import WATCH_MS, LossPushes, Reached, due, reached
from propfirm.customers.notifications import NOTICE_KINDS, PUSH_ONLY, loss_warning_notice
from propfirm.customers.push import PAGES, URGENT
from propfirm.policy import DEFAULT_POLICY, Policy, PolicyError, WarningsPolicy, parse_policy
from propfirm.settings.notices import Notices

LEVELS = (50, 75, 90)
RESET = 1_765_500_000_000  # the trading day's next reset, ms


def live(equity: int, *, status: str = "active", reset: int = RESET) -> dict[str, Any]:
    """A 100K account: daily limit 5,000 (floor 95,000), maximum 10,000
    (floor 90,000), in cents."""
    return {
        "account_id": "ACC00000001",
        "status": status,
        "equity_cents": equity,
        "daily_floor_cents": 9_500_000,
        "daily_loss_limit_cents": 500_000,
        "max_floor_cents": 9_000_000,
        "max_loss_limit_cents": 1_000_000,
        "next_reset_ts": reset,
    }


# --- the level reached and what is due ---------------------------------------------------


def test_nothing_is_reached_below_the_first_level() -> None:
    assert reached(live(10_000_000), LEVELS) == []
    assert reached(live(9_750_001), LEVELS) == []  # daily 49.9998 %


def test_each_limit_names_its_period() -> None:
    # daily 4,000 of 5,000 used (80 %), maximum 4,000 of 10,000 (40 %)
    assert reached(live(9_600_000), LEVELS) == [Reached("daily", RESET, 75)]
    # daily 100 %, maximum 5,000 of 10,000 (50 %): the floor names the period
    assert reached(live(9_500_000), LEVELS) == [
        Reached("daily", RESET, 90),
        Reached("max", 9_000_000, 50),
    ]


def test_an_account_not_active_or_without_a_figure_has_none() -> None:
    for status in ("breached", "passed", "expired"):
        assert reached(live(9_500_000, status=status), LEVELS) == []
    assert reached({**live(9_500_000), "equity_cents": True}, LEVELS) == []
    assert reached({**live(9_500_000), "status": None}, LEVELS) == []
    # an older engine without the reset: only the maximum limit is watched
    older = {k: v for k, v in live(9_500_000).items() if k != "next_reset_ts"}
    assert reached(older, LEVELS) == [Reached("max", 9_000_000, 50)]


def test_only_a_higher_level_of_the_same_period_is_due() -> None:
    now = [Reached("daily", RESET, 75), Reached("max", 9_000_000, 50)]
    assert due(now, {}) == now
    assert due(now, {("daily", RESET): 50}) == now  # 75 is new
    assert due(now, {("daily", RESET): 75, ("max", 9_000_000): 50}) == []
    assert due(now, {("daily", RESET): 90}) == [Reached("max", 9_000_000, 50)]
    # a new trading day, or a floor that moved up, starts the levels again
    assert due(now, {("daily", RESET - 86_400_000): 90, ("max", 8_900_000): 90}) == now


# --- the watch ----------------------------------------------------------------------------


class FakePolicy:
    def __init__(self, warnings: WarningsPolicy) -> None:
        self.warnings = warnings

    async def current(self) -> Any:
        return self

    async def version(self) -> int:
        return 7

    async def notices(self) -> Notices:
        return Notices()


class FakeLive:
    def __init__(self, view: dict[str, Any] | None) -> None:
        self.view = view
        self.reads = 0

    async def account(self, account_id: str) -> dict[str, Any] | None:
        self.reads += 1
        return self.view


class FakeSwitch:
    def __init__(self, key: str | None) -> None:
        self.key = key

    async def public_key(self) -> str | None:
        return self.key


class FakeStore:
    """The outbox: what `warn` wrote, deduplicated as the store does."""

    def __init__(self) -> None:
        self.notices: list[tuple[str, str, Reached, int, int]] = []
        self.warn_calls = 0

    async def watched(self) -> list[tuple[str, str]]:
        return [("ACC00000001", "CIF00000001")]

    async def warn(
        self,
        cif: str,
        acc: str,
        now: Iterable[Reached],
        ts: int,
        version: int,
        notices: Notices | None,
    ) -> list[str]:
        self.warn_calls += 1
        sent: dict[tuple[str, int], int] = {}
        for _, _, r, _, _ in self.notices:
            sent[(r.limit, r.arm)] = max(sent.get((r.limit, r.arm), 0), r.level)
        out = []
        for r in due(now, sent):
            self.notices.append((cif, acc, r, ts, version))
            out.append(f"NTF{len(self.notices):08d}")
        return out


def watcher(
    view: dict[str, Any] | None,
    *,
    warnings: WarningsPolicy | None = None,
    key: str | None = "pub",
    store: FakeStore | None = None,
) -> tuple[LossPushes, FakeStore, FakeLive]:
    store = store or FakeStore()
    source = FakeLive(view)
    loss = LossPushes(
        store,
        FakePolicy(warnings or WarningsPolicy()),
        source,
        FakeSwitch(key),
    )
    return loss, store, source


def test_a_level_is_written_once_and_a_higher_one_again() -> None:
    async def scenario() -> None:
        loss, store, source = watcher(live(9_600_000))
        assert await loss.watch(1_000) == 1
        assert [n[2] for n in store.notices] == [Reached("daily", RESET, 75)]
        assert store.notices[0][4] == 7  # the settings version
        assert await loss.watch(1_000 + WATCH_MS) == 0
        assert store.warn_calls == 1  # the memo spares the outbox a read
        source.view = live(9_540_000)  # daily 92 %
        assert await loss.watch(1_000 + 2 * WATCH_MS) == 1
        assert store.notices[-1][2] == Reached("daily", RESET, 90)
        source.view = live(9_600_000, reset=RESET + 86_400_000)  # the next day, 80 %
        assert await loss.watch(1_000 + 3 * WATCH_MS) == 1
        assert store.notices[-1][2] == Reached("daily", RESET + 86_400_000, 75)

    asyncio.run(scenario())


def test_a_restart_reads_what_was_sent_from_the_outbox() -> None:
    async def scenario() -> None:
        first, store, _ = watcher(live(9_600_000))
        assert await first.watch(1_000) == 1
        again, _, _ = watcher(live(9_600_000), store=store)
        assert await again.watch(2_000) == 0
        assert len(store.notices) == 1

    asyncio.run(scenario())


def test_the_watch_waits_between_looks() -> None:
    async def scenario() -> None:
        loss, _, source = watcher(live(10_000_000))
        await loss.watch(1_000)
        await loss.watch(1_000 + WATCH_MS - 1)
        assert source.reads == 1
        await loss.watch(1_000 + WATCH_MS)
        assert source.reads == 2

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("warnings", "key"),
    [
        (WarningsPolicy(on=False), "pub"),
        (WarningsPolicy(push=False), "pub"),
        (WarningsPolicy(), None),  # no key pair in force: push is off
    ],
)
def test_nothing_is_read_or_written_while_off(warnings: WarningsPolicy, key: str | None) -> None:
    async def scenario() -> None:
        loss, store, source = watcher(live(9_500_000), warnings=warnings, key=key)
        assert await loss.watch(1_000) == 0
        assert source.reads == 0 and store.notices == []

    asyncio.run(scenario())


def test_an_account_without_a_live_view_is_skipped() -> None:
    async def scenario() -> None:
        loss, store, _ = watcher(None)
        assert await loss.watch(1_000) == 0 and store.warn_calls == 0

    asyncio.run(scenario())


def test_one_failing_account_does_not_stop_the_watch() -> None:
    class Broken(FakeStore):
        async def warn(self, *args: Any, **kwargs: Any) -> list[str]:
            raise RuntimeError("database gone")

    async def scenario() -> None:
        store = Broken()
        loss, _, _ = watcher(live(9_600_000), store=store)
        assert await loss.watch(1_000) == 0
        # not remembered as sent: tried again at the next look
        good = FakeStore()
        loss._store = good
        assert await loss.watch(1_000 + WATCH_MS) == 1

    asyncio.run(scenario())


# --- the notice ---------------------------------------------------------------------------


def test_the_notice_names_the_account_the_limit_and_the_level() -> None:
    n = loss_warning_notice("ada@example.com", "Ada Trader", "ACC00000001", "daily", 75)
    assert n.kind == "loss_warning" and n.recipient == "ada@example.com"
    assert n.subject == "Account ACC00000001: 75% of the daily loss limit used"
    assert "Hello Ada Trader," in n.body and "75% of the daily loss limit" in n.body
    top = loss_warning_notice("ada@example.com", "Ada Trader", "ACC00000001", "max", 90)
    assert top.subject == "Account ACC00000001: 90% of the maximum loss limit used"


def test_it_is_pushed_urgently_to_the_accounts_page_and_never_emailed() -> None:
    assert "loss_warning" in NOTICE_KINDS
    assert sorted(PUSH_ONLY) == ["loss_warning", "marketing"]
    assert PAGES["loss_warning"] == "/accounts" and "loss_warning" in URGENT


# --- the policy switch --------------------------------------------------------------------


def _with_warnings(section: dict[str, Any]) -> Policy:
    data: dict[str, Any] = tomllib.loads(DEFAULT_POLICY.read_text("utf-8"))
    data["warnings"] = section
    return parse_policy(data)


def test_push_is_on_unless_the_policy_says_off() -> None:
    assert _with_warnings({"on": True, "levels": [50]}).warnings.push is True
    off = _with_warnings({"on": True, "levels": [50], "push": False}).warnings
    assert off == WarningsPolicy(on=True, levels=(50,), push=False)
    with pytest.raises(PolicyError):
        _with_warnings({"on": True, "levels": [50], "push": "yes"})
