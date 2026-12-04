"""Trading conditions as rule AC03 sees them: everything on an instrument but
its swap rates and dated holiday closures, which need no notice."""

from collections.abc import Iterable, Mapping
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

from propfirm.journal.codec import digest
from propfirm.journal.machine import CODEC
from propfirm.trading.instruments import InstrumentSpec


def notified(spec: InstrumentSpec) -> InstrumentSpec:
    """`spec` without what changes at once."""
    hours = None if spec.hours is None else replace(spec.hours, closures=())
    return replace(spec, swap=None, hours=hours)


def conditions_digest(instruments: Iterable[InstrumentSpec]) -> str:
    """Names one exact set of notified conditions: a notice is bound to it."""
    ordered = sorted(instruments, key=lambda s: s.name)
    return digest(CODEC.encode(tuple(notified(s) for s in ordered)))


def described(spec: InstrumentSpec) -> dict[str, str]:
    """The notified conditions of one symbol, as comparable text."""
    kept = notified(spec)
    return {
        "leverage": f"{spec.leverage.numerator}/{spec.leverage.denominator}",
        "commission": f"{spec.commission.numerator}/{spec.commission.denominator}",
        "max_order": str(spec.max_order_volume_per_100k),
        "max_symbol": str(spec.max_symbol_volume_per_100k),
        "spread": digest(CODEC.encode(spec.spread_model)),
        "hours": "" if kept.hours is None else digest(CODEC.encode(kept.hours)),
        "close_only": "yes" if spec.close_only else "no",
    }


def _percent(share: str) -> str:
    value = Fraction(share) * 100
    return f"{(Decimal(value.numerator) / Decimal(value.denominator)).normalize():f}"


def _lots(hundredths: str) -> str:
    whole, part = divmod(int(hundredths), 100)
    return f"{whole}.{part:02d}"


def _words(field: str, old: str, new: str) -> str:
    match field:
        case "leverage":
            a, b = (v.removesuffix("/1") for v in (old, new))
            return f"Leverage 1:{a} becomes 1:{b}"
        case "commission":
            return f"Commission {_percent(old)} % of position value becomes {_percent(new)} %"
        case "max_order" | "max_symbol":
            what = "order" if field == "max_order" else "symbol"
            return f"Largest volume per {what} per $100,000: {_lots(old)} lots becomes {_lots(new)}"
        case "close_only":
            if new == "yes":
                return "Close only: positions can be closed but no new ones opened"
            return "Open again for new positions"
        case "spread":
            return "Spread settings change"
        case _:
            return "Weekly trading hours change"


def changes_in_words(
    in_force: Mapping[str, Mapping[str, str]], instruments: Iterable[InstrumentSpec]
) -> tuple[str, ...]:
    """What `instruments` change against the conditions in force (as
    `described`), one line per distinct change with its symbols."""
    found: dict[str, list[str]] = {}
    for spec in instruments:
        old = in_force.get(spec.name)
        if old is None:
            continue
        for field, new in described(spec).items():
            if field in old and old[field] != new:
                found.setdefault(_words(field, old[field], new), []).append(spec.name)
    return tuple(f"{what}: {', '.join(names)}" for what, names in found.items())
