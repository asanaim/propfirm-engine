"""Vendor cost units (M0; D-15.143), search positions (M5; D-15.150), page
speed measures (M3; D-15.154) and vendor costs (M6; D-15.158).

A vendor call can cost less than a cent (a SERP check is $0.0006), so the
engine meters vendor spend in whole micro dollars (1 USD = 1,000,000):
integers, as CLAUDE.md asks of money, and exact at these prices. This is a
meter of what the engine spent at a vendor, never a ledger amount; caps are
set in cents and converted exactly. Showing spend in cents rounds up (a
part cent spent counts as a cent), by the one named function below.
"""

from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation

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


def scaled_half_up(value: float | int | str, scale: int) -> int:
    """`value` times `scale` as a whole number, rounded half up from the
    decimal the source wrote (a float by its shortest repr, a string as
    given). Page speed (M3) stores milliseconds with scale 1 (2512.5 ->
    2513), layout shift in thousandths with scale 1,000 ("0.05" -> 50) and
    the 0..1 Lighthouse score as a percentage with scale 100."""
    if isinstance(value, bool) or scale < 1:
        raise ValueError("a number and a scale of at least 1 are needed")
    text = value if isinstance(value, str) else repr(value)
    try:
        exact = Decimal(text.strip()) * scale
    except InvalidOperation:
        raise ValueError(f"not a number: {value!r}") from None
    if not exact.is_finite():
        raise ValueError(f"not a finite number: {value!r}")
    return int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def usd_to_micro_up(value: float | int | str) -> int:
    """A vendor's reported cost in dollars (DataForSEO's `cost`, M6) as
    whole micro dollars, rounded up: a part micro dollar spent counts as
    one, so the meter never shows less than the vendor charged."""
    if isinstance(value, bool):
        raise ValueError("a cost must be a number")
    text = value if isinstance(value, str) else repr(value)
    try:
        exact = Decimal(text.strip()) * 1_000_000
    except InvalidOperation:
        raise ValueError(f"not a cost: {value!r}") from None
    if not exact.is_finite() or exact < 0:
        raise ValueError(f"not a cost: {value!r}")
    return int(exact.to_integral_value(rounding=ROUND_CEILING))
