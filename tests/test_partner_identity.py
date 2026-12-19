"""When a partner's own identity check counts for cash out (D-15.145): the
verified person must be the customer on record, of age on the day verified,
and from a document country neither gated nor refused by the program."""

from dataclasses import replace
from datetime import UTC, date, datetime

from propfirm.customers.onboarding_store import KycResult
from propfirm.customers.partner_identity import refusals
from propfirm.customers.store import CifRecord
from propfirm.policy import load_policy

VERIFIED = int(datetime(2026, 12, 19, tzinfo=UTC).timestamp() * 1000)
CIF = CifRecord(
    "CIF00000001", "sub", "a@example.com", "Ada Trader", date(1990, 5, 17), "DE", "registered", 0
)


def result(**changes: object) -> KycResult:
    base = KycResult("KYC00000001", "approved", "Ada Trader", date(1990, 5, 17), "DE", VERIFIED)
    return replace(base, **changes)  # type: ignore[arg-type]


def test_the_customer_on_record_counts() -> None:
    assert refusals(load_policy(), CIF, result()) == []
    # names compare as onboarding compares them (case and spacing aside)
    assert refusals(load_policy(), CIF, result(full_name="ADA  trader")) == []


def test_another_person_does_not_count() -> None:
    other = result(full_name="Bea Other", date_of_birth=date(1991, 1, 1))
    assert refusals(load_policy(), CIF, other) == ["full_name", "date_of_birth"]


def test_age_is_read_on_the_day_verified() -> None:
    policy = load_policy()
    young = replace(CIF, date_of_birth=date(2009, 12, 20))
    found = refusals(policy, young, result(date_of_birth=date(2009, 12, 20)))
    assert found == [f"age:16<{policy.access.min_age}"]


def test_gated_and_refused_document_countries_do_not_count() -> None:
    policy = load_policy()
    gated = replace(
        policy,
        access=replace(policy.access, country_gating=True, blocked_countries=frozenset({"KP"})),
    )
    assert refusals(gated, CIF, result(document_country="KP")) == ["document:KP"]
    refused = replace(
        policy, referrals=replace(policy.referrals, refused_countries=frozenset({"IR"}))
    )
    assert refusals(refused, CIF, result(document_country="IR")) == ["partner_country:IR"]
