"""Where an order came from (build plan section 11, line 1; D-15.52).

Every new order keeps a channel, the partner who referred the customer, and
the link tags of the visit that led to it (source, medium, campaign) with
the referring site's host. The portal reads the tags from the first page of
the visit and sends them with the order; the partner is read here, from
the customer's referral (D-14.15), never from the browser.

Channel, first rule that applies:
- `partner`: the customer was referred (every order of theirs);
- `paid`, `email`, `social`: the link's medium is in that list of the
  policy's `[sources]`;
- `search`, `social`: the referring site's host is in that list;
- `other`: any other link tag or referring site;
- `direct`: nothing at all.

Values that are not short lower case tags or host names are dropped, never
stored, so an order is never refused for its tags and no free text is
kept. Reporting only: no rule, decision or price reads it.
"""

import datetime as dt
from dataclasses import dataclass

from propfirm.policy import SOURCE_HOST, SOURCE_TAG, SourcesPolicy

CHANNELS = ("partner", "paid", "email", "social", "search", "other", "direct")
MAX_TEXT = 256  # longest value the API accepts for any landing field


@dataclass(frozen=True, slots=True)
class Landing:
    """The visit that led to an order, as cleaned by `landing`."""

    source: str | None = None
    medium: str | None = None
    campaign: str | None = None
    referrer_host: str | None = None


@dataclass(frozen=True, slots=True)
class OrderSource:
    """What is kept with the order."""

    channel: str
    partner: str | None  # the referral code the customer registered with
    source: str | None
    medium: str | None
    campaign: str | None
    referrer_host: str | None


def tag(value: str | None) -> str | None:
    """A link tag kept lower case, spaces as `_`; None if empty or not a
    short tag (a-z, 0-9, `.`, `_`, `+`, `-`, at most 64)."""
    if value is None:
        return None
    cleaned = "_".join(value.strip().lower().split())
    return cleaned if SOURCE_TAG.fullmatch(cleaned) else None


def host(value: str | None) -> str | None:
    """A referring site's host name, lower case, without a trailing dot or
    a leading `www.`; None if empty or not a host name."""
    if value is None:
        return None
    cleaned = value.strip().lower().rstrip(".")
    cleaned = cleaned.removeprefix("www.")
    return cleaned if SOURCE_HOST.fullmatch(cleaned) else None


def landing(
    source: str | None = None,
    medium: str | None = None,
    campaign: str | None = None,
    referrer_host: str | None = None,
) -> Landing:
    """A landing from what the browser sent, each value cleaned or dropped."""
    return Landing(tag(source), tag(medium), tag(campaign), host(referrer_host))


def host_matches(name: str, entry: str) -> bool:
    """Whether host `name` is `entry`: a domain and its subdomains when the
    entry has a dot, any label of the host when it has none."""
    if "." in entry:
        return name == entry or name.endswith("." + entry)
    return entry in name.split(".")


def classify(rules: SourcesPolicy, seen: Landing | None, partner: str | None) -> OrderSource:
    """The order's source (see the module text for the order of the rules)."""
    visit = seen if seen is not None else Landing()
    referrer = visit.referrer_host
    channel = "direct"
    if partner is not None:
        channel = "partner"
    elif visit.medium in rules.paid_mediums:
        channel = "paid"
    elif visit.medium in rules.email_mediums:
        channel = "email"
    elif visit.medium in rules.social_mediums:
        channel = "social"
    elif referrer is not None and any(host_matches(referrer, h) for h in rules.search_hosts):
        channel = "search"
    elif referrer is not None and any(host_matches(referrer, h) for h in rules.social_hosts):
        channel = "social"
    elif any(v is not None for v in (visit.source, visit.medium, visit.campaign, referrer)):
        channel = "other"
    return OrderSource(
        channel=channel,
        partner=partner,
        source=visit.source,
        medium=visit.medium,
        campaign=visit.campaign,
        referrer_host=referrer,
    )


@dataclass(frozen=True, slots=True)
class SourceLine:
    """One line of the sales by source report: orders placed in the range
    with this channel, partner, source and campaign."""

    channel: str  # or `unrecorded`: orders from before sources were kept
    partner: str | None
    source: str | None
    campaign: str | None
    placed: int  # orders placed (free trials left out)
    paid: int  # of them, orders paid
    paid_cents: int  # what the paid orders were paid


def sorted_lines(lines: list[SourceLine]) -> list[SourceLine]:
    """Most paid first, then by channel, partner, source and campaign, so
    the report reads the same on every request."""
    return sorted(
        lines,
        key=lambda x: (
            -x.paid_cents,
            -x.paid,
            -x.placed,
            x.channel,
            x.partner or "",
            x.source or "",
            x.campaign or "",
        ),
    )


def month_span(first: str, last: str) -> tuple[int, int]:
    """The UTC months `first` to `last` (YYYY-MM, both included) as a start
    (inclusive) and an end (exclusive), ms UTC. ValueError if `last` is
    before `first` or either is not a month."""

    def start_of(month: str) -> dt.datetime:
        year, number = (int(p) for p in month.split("-"))
        return dt.datetime(year, number, 1, tzinfo=dt.UTC)

    start, end = start_of(first), start_of(last)
    if end < start:
        raise ValueError("to is before from")
    after = dt.datetime(end.year + end.month // 12, end.month % 12 + 1, 1, tzinfo=dt.UTC)
    return int(start.timestamp()) * 1000, int(after.timestamp()) * 1000


@dataclass(frozen=True, slots=True)
class OrderConsent:
    """What the buyer agreed to when ordering (D-15.80): each policy page in
    force as (slug, version), all accepted already (rule AC10), and whether
    the two checkout boxes were ticked (True from the portal; False from a
    client that does not send them)."""

    pages: tuple[tuple[str, int], ...]
    ticked: bool
