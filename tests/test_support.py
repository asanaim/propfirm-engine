"""Support tickets: files, status, disputes, policy, notice, permissions
(rule AC21; D-15.7). The flows are in tests/integration/test_support.py."""

import base64
from dataclasses import replace

import pytest

from propfirm.customers.notifications import ticket_notice
from propfirm.customers.support import (
    FILE_MAX,
    TicketRefused,
    check_file,
    dispute_stage,
    ticket_status,
)
from propfirm.policy import PolicyError, SupportPolicy, load_policy
from propfirm.staff.model import Access, Tier

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 8
PDF = b"%PDF-1.7\n"


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


@pytest.mark.parametrize(
    ("name", "data", "expected", "mime"),
    [
        ("screen.png", PNG, "screen.png", "image/png"),
        ("photo.JPEG", JPEG, "photo.jpg", "image/jpeg"),
        ("statement.pdf", PDF, "statement.pdf", "application/pdf"),
        # named by what it is, not by what it says it is
        ("invoice.pdf", PNG, "invoice.png", "image/png"),
        ("../../etc/passwd", PDF, "etc_passwd.pdf", "application/pdf"),
        ("<script>.png", PNG, "script_.png", "image/png"),
        ("...", PNG, "file.png", "image/png"),
    ],
)
def test_a_file_is_judged_by_its_bytes(name: str, data: bytes, expected: str, mime: str) -> None:
    upload = check_file(name, b64(data))
    assert (upload.name, upload.mime, upload.content) == (expected, mime, data)


@pytest.mark.parametrize(
    "data",
    [
        "not base64!",
        b64(b""),
        b64(b"MZ\x90\x00"),  # a program
        b64(b"<svg onload=alert(1)>"),  # an image that runs script
        b64(PNG + b"\x00" * FILE_MAX),
    ],
)
def test_other_files_are_refused(data: str) -> None:
    with pytest.raises(TicketRefused) as refused:
        check_file("x.png", data)
    assert refused.value.code == "file"


def test_the_status_comes_from_the_records() -> None:
    assert ticket_status(None, False) == "pending"
    assert ticket_status(None, True) == "answered"
    assert ticket_status("reopened", False) == "pending"
    assert ticket_status("closed", True) == "closed"


def test_where_a_dispute_stands() -> None:
    assert dispute_stage("technical", ["decided"]) is None
    assert dispute_stage("breach_dispute", []) == "open"
    assert dispute_stage("payout_dispute", ["decided"]) == "decided"
    assert dispute_stage("payout_dispute", ["decided", "appealed"]) == "appealed"
    assert dispute_stage("breach_dispute", ["decided", "appealed", "appeal_decided"]) == "final"


def test_the_support_policy() -> None:
    support = load_policy().support
    assert (support.dispute_days, support.appeal_days, support.open_tickets) == (30, 14, 5)
    with pytest.raises(PolicyError):
        replace(SupportPolicy(), appeal_days=0)


def test_the_email_carries_no_message() -> None:
    notice = ticket_notice("a@example.com", "Ada Trader", "TKT00000001", "Payout", "A new reply")
    assert notice.kind == "ticket_answered"
    assert notice.subject == "A new reply on your ticket TKT00000001"
    assert "Sign in and open Support" in notice.body


def test_the_desk_that_made_the_call_decides() -> None:
    def person(levels: dict[str, Tier]) -> Access:
        return Access("s", "directory", max(levels.values()), frozenset(levels), levels=levels)

    risk_specialist = person({"risk": Tier.SPECIALIST})
    assert risk_specialist.has("dispute.breach")
    assert not risk_specialist.has("dispute.payout")
    assert not risk_specialist.has("appeal.breach")
    risk_lead = person({"risk": Tier.LEAD, "support": Tier.ASSOCIATE})
    assert risk_lead.has("appeal.breach") and not risk_lead.has("appeal.payout")
    assert risk_lead.has("ticket.work")
    assert not person({"payouts": Tier.LEAD}).has("ticket.work")
