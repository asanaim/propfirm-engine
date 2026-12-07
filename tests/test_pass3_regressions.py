"""Regressions from the third external audit pass (Dec 2026), unit level:
D01 the invoice currency, D02 a corrupt anchor store, D04 legacy staff
roles in production, D05 the country header, D06 the payout day's P&L,
D08 a moved release. Database paths are in
tests/integration/test_pass3_regressions.py."""

import asyncio
from fractions import Fraction
from pathlib import Path

import pytest

from propfirm.api.app import header_country
from propfirm.customers.payouts import FAIL, PASS, eligibility
from propfirm.customers.rails import RailRejected
from propfirm.journal.anchor import AnchorCorrupt, AnchorError, FileAnchorStore
from propfirm.journal.machine import CODEC
from propfirm.newsfeed.alerts import MOVED_KIND, SourceAlerts
from propfirm.newsfeed.collector import Collector
from propfirm.rules.calendar import utc_ms
from propfirm.rules.products import RULESETS
from tests.rules_rig import RulesRig, ny
from tests.test_audit import T0, FakeStore, ListSink, auditor, chain
from tests.test_newsfeed import NOW as NEWS_NOW
from tests.test_newsfeed import FlakyMailer, Live, MemorySources, Notices, collector
from tests.test_pass1_regressions import forged
from tests.test_payouts import D2, D3, NOW, POLICY, funded
from tests.test_rails import rail, signed

ROOT = Path(__file__).resolve().parents[1]

# --- D01: an invoice in another currency is never read as US cents -------------------------


def notice(**extra: object) -> dict[str, object]:
    return {"invoice_id": 7, "payment_status": "finished", "price_amount": "55", **extra}


@pytest.mark.parametrize("currency", ["jpy", "eur", "usdt"])
def test_a_notice_priced_in_another_currency_is_refused(currency: str) -> None:
    with pytest.raises(RailRejected, match="not usd"):
        rail().parse(*signed(notice(price_currency=currency)))


@pytest.mark.parametrize("extra", [{}, {"price_currency": "usd"}, {"price_currency": "USD"}])
def test_a_usd_notice_is_read(extra: dict[str, object]) -> None:
    event = rail().parse(*signed(notice(**extra)))
    assert (event.kind, event.amount_cents) == ("paid", 5_500)


# --- D02: a corrupt anchor store is tampering, not an outage --------------------------------


@pytest.mark.parametrize(
    "content", [b"not json\n", b'{"journal": "x"}\n', "café\n".encode(), b"\xff\xfe\n"]
)
def test_a_corrupt_anchor_store_ships_nothing(tmp_path: Path, content: bytes) -> None:
    (tmp_path / "anchors.jsonl").write_bytes(content)
    anchors = FileAnchorStore(tmp_path / "anchors.jsonl")
    with pytest.raises(AnchorCorrupt):
        asyncio.run(anchors.anchors("any"))
    store, sink = FakeStore(forged(chain(3))), ListSink()
    status = asyncio.run(auditor(store, anchors, [sink], [T0]).run_once())
    assert status.broken_seq == 0 and status.verified_seq == 0
    assert [r.event.action for r in sink.got] == ["audit.chain_broken"]


def test_an_anchor_store_that_cannot_be_read_is_an_outage(tmp_path: Path) -> None:
    (tmp_path / "anchors.jsonl").mkdir()
    with pytest.raises(AnchorError) as exc:
        asyncio.run(FileAnchorStore(tmp_path / "anchors.jsonl").anchors("any"))
    assert not isinstance(exc.value, AnchorCorrupt)


# --- D04: production takes Office access from the directory only ----------------------------


def test_production_turns_legacy_staff_roles_off() -> None:
    prod = (ROOT / "compose.prod.yaml").read_text("utf-8")
    assert '      STAFF_LEGACY_ROLES: "0"\n' in prod
    assert "      STAFF_OWNERS: ${STAFF_OWNERS:-}\n" in prod  # the owners come from the directory


# --- D05: the country header is a country code or nothing -----------------------------------


@pytest.mark.parametrize(
    ("raw", "country"),
    [("BD", "BD"), (" gb ", "GB"), ("=1+2", None), ("XYZ", None), ("", None), ("1A", None)],
)
def test_the_country_header_is_two_letters_or_none(raw: str, country: str | None) -> None:
    assert header_country({"X-Country": raw}, "X-Country") == country
    assert header_country({"X-Country": raw}, None) is None  # not named: never read


# --- D06: the payout day counts only what came after the payout ------------------------------


def statuses(account: object) -> dict[str, str]:
    return {c.name: c.status for c in eligibility(POLICY, account, NOW).checks}  # type: ignore[arg-type]


def test_the_next_period_leaves_out_the_payout_days_earlier_profit() -> None:
    half = Fraction(1, 2)
    # $400 on D2 before a payout that day, $200 after it, $200 on D3
    day_pnl = ((D2, 60_000), (D3, 20_000))
    paid_d2 = funded(consistency=half, last_payout_at=D2 + 12 * 3_600_000, day_pnl=day_pnl)
    assert statuses(paid_d2)["consistency"] == FAIL  # 600 of 800 > half
    exact = funded(
        consistency=half,
        last_payout_at=D2 + 12 * 3_600_000,
        day_pnl=day_pnl,
        payout_day_pnl=(D2, 40_000),
    )
    assert statuses(exact)["consistency"] == PASS  # 200 and 200: 200 of 400


def test_the_supervisor_keeps_the_payout_days_earlier_pnl() -> None:
    day = ny(2026, 11, 16, 10)
    rig = RulesRig(RULESETS["instant-funded-v4"], 2_500_000, day)
    rig.round_trip(130, day)  # +$1,300 that day
    before = dict(rig.sup.day_pnl("A"))[rig.sup.state().day or 0]
    rig.sup.debit_payout("A", 50_000, "po-1", day + 5_000)
    (_, pnl) = rig.sup.last_payout("A") or (0, 0)
    assert pnl == before and before > 0
    state = rig.sup.state()
    (account,) = state.accounts
    assert account.last_payout == rig.sup.last_payout("A")
    text = CODEC.encode(state)
    assert CODEC.decode(text) == state  # kept in snapshots
    restored = RulesRig(RULESETS["instant-funded-v4"], 2_500_000, day)
    assert '"last_payout"' not in CODEC.encode(restored.sup.state())  # absent until a payout


# --- D08: a moved release tells the news desk -----------------------------------------------


def test_a_moved_release_alerts_the_news_desk_once() -> None:
    moved_from = utc_ms("2026-11-16T13:00", "UTC")
    run, _, _ = collector(Live({"2026-11-16-ca-cpi": moved_from}))
    mailer, notices = FlakyMailer(), Notices()
    alerts = SourceAlerts(MemorySources(), mailer, ("risk@firm.example",), notices=notices)
    alerted = Collector(
        run.desk, Live({"2026-11-16-ca-cpi": moved_from}), run._fetch, alerts=alerts
    )
    asyncio.run(alerted.run(NEWS_NOW))
    moved = [s for _, s, _ in mailer.sent if s.startswith("News release moved")]
    assert moved == ["News release moved: 2026-11-16-ca-cpi"]
    assert ("news.desk", MOVED_KIND, "news-moved:2026-11-16-ca-cpi-at0830", True) in notices.posted
    body = next(b for _, s, b in mailer.sent if s.startswith("News release moved"))
    assert "/admin/news/events/<id>/cancel" in body
    asyncio.run(alerted.run(NEWS_NOW + 60_000))  # the revised window exists now: no repeat
    assert len([s for _, s, _ in mailer.sent if s.startswith("News release moved")]) == 1
