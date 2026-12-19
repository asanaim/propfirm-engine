"""Vendor cost units (M0; D-15.143) and search positions (M5; D-15.150).

A vendor call can cost less than a cent (a SERP check is $0.0006), so the
engine meters vendor spend in whole micro dollars (1 USD = 1,000,000):
integers, as CLAUDE.md asks of money, and exact at these prices. This is a
meter of what the engine spent at a vendor, never a ledger amount; caps are
set in cents and converted exactly. Showing spend in cents rounds up (a
part cent spent counts as a cent), by the one named function below.
"""

from decimal import ROUND_HALF_UP, Decimal

MICRO_PER_CENT = 10_000


def cents_to_micro(cents: int) -> int:
    """Exact: 1 cent is 10,000 micro dollars."""
    return cents * MICRO_PER_CENT


def micro_to_cents_up(micro: int) -> int:
    """Whole cents, rounded up for a positive amount (ceiling division)."""
    return -(-micro // MICRO_PER_CENT)


def position_milli(position: float) -> int:
    """An average search position as whole thousandths (7.1235 -> 7124):
    the decimal the source wrote, rounded half up to 0.001. Positions are
    stored as integers so sums and comparisons are exact."""
    return int((Decimal(repr(position)) * 1000).quantize(Decimal(1), rounding=ROUND_HALF_UP))
