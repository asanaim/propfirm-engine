"""The serious events' emails (D-14.1, built as D-15.8): wording, values and
the built-in templates each pass the template checks (rule AC12)."""

import pytest

from propfirm.customers.notifications import (
    NOTICE_KINDS,
    PAYOUT_STAGES,
    WRITTEN,
    block_notice,
    breach_notice,
    chargeback_notice,
    item_text,
    payout_notice,
    purchase_notice,
    refund_notice,
    usd,
    void_notice,
)
from propfirm.customers.store import _MIGRATIONS
from propfirm.settings.notices import EVENTS, Notices, NoticeTemplate

T = 1_795_910_400_000  # 2026-11-29 00:00 UTC


def test_money_is_written_exactly() -> None:
    assert [usd(0), usd(5), usd(5_500), usd(120_000_00), usd(-1)] == [
        "$0.00",
        "$0.05",
        "$55.00",
        "$120,000.00",
        "-$0.01",
    ]
    assert item_text("one-step", 1_000_000) == "1-Step $10,000"
    assert item_text("new-thing", 500_000) == "new-thing $5,000"


def test_every_kind_has_a_template_and_the_migration_allows_it() -> None:
    assert set(NOTICE_KINDS) - WRITTEN <= set(EVENTS)
    assert not WRITTEN & set(EVENTS)  # a marketing message's words are its own (D-15.54)
    last = [m for _, m in _MIGRATIONS if "notifications_kind_check" in m][-1]
    for kind in NOTICE_KINDS:
        assert f"'{kind}'" in last
        if kind in WRITTEN:
            continue
        spec = EVENTS[kind]
        NoticeTemplate(kind, spec.subject, spec.body)  # the built-in passes its own checks
        Notices().render(kind, spec.sample)


def test_the_emails_say_what_happened() -> None:
    paid = purchase_notice("a@x.io", "Ada", "ORD00000001", "lite", 1_000_000, 5_500, T)
    assert paid.subject == "Payment received for order ORD00000001"
    assert "We received $55.00 for order ORD00000001 (Lite $10,000)" in paid.body
    breach = breach_notice("a@x.io", "Ada", "ACC00000001", ("daily_loss", "max_loss"), T)
    assert "the daily loss limit and the maximum loss limit" in breach.body
    assert "dispute the breach" in breach.body
    assert "review of its trading" in void_notice("a@x.io", "Ada", "ACC00000001", T).body
    assert block_notice("a@x.io", "Ada", T).subject == "Your pipridge account is restricted"
    part = refund_notice("a@x.io", "Ada", "ORD00000001", 1_000, None)
    full = refund_notice("a@x.io", "Ada", "ORD00000001", 4_500, "ACC00000001")
    assert "ended" not in part.body and "account ACC00000001 has ended" in full.body
    assert "$55.00" in chargeback_notice("a@x.io", "Ada", "ORD00000001", 5_500).body


@pytest.mark.parametrize("status", sorted(PAYOUT_STAGES))
def test_each_payout_stage(status: str) -> None:
    notice = payout_notice("a@x.io", "Ada", "PO00000001", "ACC00000002", 120_000, status)
    assert notice.subject == f"Payout PO00000001: {PAYOUT_STAGES[status][0]}"
    assert "$1,200.00" in notice.body


def test_paid_and_cancelled_send_nothing() -> None:
    # sent already told the trader; a cancel is the trader's own step
    assert set(PAYOUT_STAGES) == {"approved", "sent", "denied", "failed"}
