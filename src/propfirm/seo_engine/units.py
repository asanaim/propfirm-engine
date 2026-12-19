"""Vendor cost units (M0; D-15.143).

A vendor call can cost less than a cent (a SERP check is $0.0006), so the
engine meters vendor spend in whole micro dollars (1 USD = 1,000,000):
integers, as CLAUDE.md asks of money, and exact at these prices. This is a
meter of what the engine spent at a vendor, never a ledger amount; caps are
set in cents and converted exactly. Showing spend in cents rounds up (a
part cent spent counts as a cent), by the one named function below.
"""

MICRO_PER_CENT = 10_000


def cents_to_micro(cents: int) -> int:
    """Exact: 1 cent is 10,000 micro dollars."""
    return cents * MICRO_PER_CENT


def micro_to_cents_up(micro: int) -> int:
    """Whole cents, rounded up for a positive amount (ceiling division)."""
    return -(-micro // MICRO_PER_CENT)
