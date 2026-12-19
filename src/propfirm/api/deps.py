"""What the API runs on: the services it is given (`Deps`) and their interfaces."""

import logging
import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from fractions import Fraction
from typing import Annotated, Any, Protocol

from fastapi import Path

from propfirm.api.auth import AppClients, TokenVerifier
from propfirm.api.edge_limit import EdgeLimit
from propfirm.api.stream_slots import StreamSlots
from propfirm.audit.refusals import AnonymousRefusals
from propfirm.audit.store import AuditStore
from propfirm.customers.api_tokens import ApiTokens, Throttle
from propfirm.customers.books import Books
from propfirm.customers.captcha import Verifier, turnstile
from propfirm.customers.casework import Casework
from propfirm.customers.checkout import Checkout
from propfirm.customers.claims import Claims
from propfirm.customers.classes import Classes
from propfirm.customers.clusters import Clusters
from propfirm.customers.cohorts import Cohorts
from propfirm.customers.commission import Commission
from propfirm.customers.corrections import Corrections
from propfirm.customers.directory import TxFilter
from propfirm.customers.disputes import Disputes
from propfirm.customers.documents import Seal
from propfirm.customers.erasure import Erasures
from propfirm.customers.exposure import Exposure
from propfirm.customers.funding import Onboarding
from propfirm.customers.inbox import Inbox
from propfirm.customers.incidents import Incidents
from propfirm.customers.liability import Liabilities
from propfirm.customers.lifecycle import Lifecycle
from propfirm.customers.marketing import Marketing
from propfirm.customers.newsletter import Newsletter
from propfirm.customers.partner_identity import PartnerIdentity
from propfirm.customers.partners import Partners
from propfirm.customers.payout_service import Payouts
from propfirm.customers.preferences import Preferences
from propfirm.customers.proof import PaidPayouts
from propfirm.customers.push import Pushes
from propfirm.customers.rails import Rails
from propfirm.customers.receipts import Receipts
from propfirm.customers.reconciliation import Reconciliations
from propfirm.customers.referrals import Referrals
from propfirm.customers.request_rate import RequestRate
from propfirm.customers.reserve import (
    Evaluations,
    Reserve,
)
from propfirm.customers.reviews import ReviewRequests
from propfirm.customers.scaling import Scaling
from propfirm.customers.sign_ins import SignIns
from propfirm.customers.sources import OrderConsent, SourceLine
from propfirm.customers.stale_price import StalePrice
from propfirm.customers.statements import Statements
from propfirm.customers.store import (
    AccountRecord,
    CifRecord,
    OrderRecord,
)
from propfirm.customers.subscribers import Subscribers
from propfirm.customers.support import Support
from propfirm.customers.transfers import Transfers
from propfirm.customers.transparency import TransparencyRecords
from propfirm.customers.unpaid import UnpaidReminders
from propfirm.journal.inputs import Input
from propfirm.newsfeed.alerts import SourceAlerts
from propfirm.policy import PolicySource
from propfirm.service.feeder import now_ms
from propfirm.service.gateway import Outcome
from propfirm.settings.images import SiteImages
from propfirm.settings.methods import Vault
from propfirm.settings.newsdesk import NewsDesk
from propfirm.settings.service import Settings
from propfirm.staff.cutoff import Cutoffs
from propfirm.staff.desk import (
    ApprenticeDesk,
    StaffDesk,
)
from propfirm.staff.directory import Directory
from propfirm.staff.oversight import Oversight
from propfirm.staff.push import StaffPushes

log = logging.getLogger("propfirm.api.app")  # one logger name for the whole API


ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"


Ident = Annotated[str, Path(pattern=ID_PATTERN)]


REJECTIONS = frozenset({"OrderRejected", "InputRejected"})


TRADER_ROLES = frozenset({"trader"})


REFERRAL_LINES = 200  # statement lines the partner area shows, newest first (D-15.53)


# Employees: what each may do is a permission (`propfirm.staff.model`), from
# the staff directory; without one, Keycloak's staff and admin roles map as
# before (staff T2, admin T4).


class FeedSource(Protocol):
    """The price router's state and recent events (rule AC24)."""

    async def state(self) -> dict[str, Any] | None: ...

    async def events(self, limit: int = 50) -> list[dict[str, Any]]: ...


class LiveSource(Protocol):
    async def head(self) -> dict[str, Any] | None: ...

    async def account(self, account_id: str) -> dict[str, Any] | None: ...

    async def quotes(self) -> dict[str, dict[str, Any]]: ...

    async def news(self) -> list[dict[str, Any]]: ...


class ClassStore(Protocol):
    async def account_class(self, acc: str) -> tuple[str, str, int] | None: ...

    async def set_account_class(
        self, acc: str, cls: str, reason: str, by: str, ts: int
    ) -> None: ...

    async def account(self, acc: str) -> AccountRecord | None: ...


class CodeStore(Protocol):
    """Discount codes (D-14.14)."""

    async def codes(self) -> list[dict[str, Any]]: ...

    async def code_changes(self, code: str) -> list[dict[str, object]]: ...

    async def create_code(
        self,
        code: str,
        discount: Fraction,
        expires_at: int | None,
        max_uses: int | None,
        by: str,
        reason: str,
        ts: int,
    ) -> None: ...

    async def switch_code(self, code: str, on: bool, by: str, reason: str, ts: int) -> bool: ...


class LeaderboardStore(Protocol):
    async def leaderboard_entrants(self) -> list[tuple[AccountRecord, str, str]]: ...

    async def leaderboard_visible(self, cif: str) -> bool: ...

    async def set_leaderboard_visible(self, cif: str, visible: bool, ts: int) -> None: ...


class HistorySource(Protocol):
    async def account_events(
        self, account_id: str, after_seq: int = 0, limit: int = 200
    ) -> list[dict[str, Any]]: ...

    async def bars(
        self, symbol: str, interval: str, limit: int = 300, before: int | None = None
    ) -> list[dict[str, int]]: ...


class Submitter(Protocol):
    async def submit(self, item: Input, wait_s: float = 5.0) -> Outcome: ...

    async def outcome(self, entry_id: str, wait_s: float) -> Outcome: ...


class Traders(Protocol):
    async def counts(self) -> dict[str, int]: ...

    async def traders(
        self,
        segment: str = "all",
        q: str | None = None,
        limit: int = 200,
        offset: int = 0,
        *,
        cif_only: bool = False,
    ) -> list[dict[str, Any]]: ...

    async def trader(self, cif: str) -> dict[str, Any] | None: ...

    async def sign_ins(self, cif: str, since: int, limit: int = 50) -> dict[str, Any]: ...


class ReportSource(Protocol):
    async def transactions(
        self, f: TxFilter, limit: int = 100, offset: int = 0
    ) -> dict[str, Any]: ...

    async def emails(
        self, delivery: str | None = None, limit: int = 100, offset: int = 0
    ) -> list[dict[str, Any]]: ...


class SystemSource(Protocol):
    async def info(self) -> dict[str, Any]: ...


class SalesSource(Protocol):
    async def sales_by_source(self, start: int, end: int) -> list[SourceLine]: ...


class AccountList(Protocol):
    """Every trading account, for the back office list."""

    async def all_accounts(
        self, stage: str | None = None, ref: str | None = None, limit: int = 2_000
    ) -> list[AccountRecord]: ...


class Customers(Protocol):
    async def cif_by_subject(self, subject: str) -> CifRecord | None: ...

    async def account_owner(self, acc: str) -> str | None: ...

    async def accounts_for(self, cif: str) -> list[AccountRecord]: ...

    async def orders_for(self, cif: str) -> list[OrderRecord]: ...

    async def order(self, ord_id: str) -> OrderRecord | None: ...
    async def consent_of(self, ord_id: str) -> OrderConsent | None: ...

    async def account(self, acc: str) -> AccountRecord | None: ...

    async def cif(self, cif: str) -> CifRecord | None: ...


def _today() -> date:
    return datetime.now(UTC).date()


@dataclass(frozen=True, slots=True)
class Deps:
    live: LiveSource
    history: HistorySource
    gateway: Submitter
    verifier: TokenVerifier
    customers: Customers
    checkout: Checkout | None = None
    policy: PolicySource | None = None  # the policy in force
    settings: Settings | None = None  # admin changes
    lifecycle: Lifecycle | None = None  # stage progression
    onboarding: Onboarding | None = None  # funded onboarding
    cases: Casework | None = None  # integrity, fraud and compliance cases
    payouts: Payouts | None = None  # payout wallets, requests and approvals
    traders: Traders | None = None  # traders by status, and each trader's file (AC19)
    reports: ReportSource | None = None  # transaction and email logs (AC20)
    sales_sources: SalesSource | None = None  # sales by source (D-15.52)
    system: SystemSource | None = None  # versions and parts for admins (AC23)
    public_url: str | None = None  # the portal's address, for canonical links (D10)
    news: NewsDesk | None = None  # restricted-events calendar and the risk desk's actions
    source_alerts: SourceAlerts | None = None  # news sources the collector cannot read
    staff: Directory | None = None  # the staff directory; None: Keycloak roles only
    desk: StaffDesk | None = None  # the staff page: duties, notifications, messages
    cutoffs: Cutoffs | None = None  # leavers' logins disabled at the identity provider
    apprentices: ApprenticeDesk | None = None  # apprentices' proposals to their mentors
    oversight: Oversight | None = None  # sign-ins, dormant accounts, reviews, anomalies
    audit: AuditStore | None = None  # the security audit trail (7b); None: not recorded
    refusals: AnonymousRefusals = field(default_factory=AnonymousRefusals)  # D-15.136
    leaderboard: LeaderboardStore | None = None  # the public leaderboard and its opt-outs
    codes: CodeStore | None = None  # the coupons screen (D-14.14)
    referrals: Referrals | None = None  # the referral ledger (D-14.15)
    commission: Commission | None = None  # partner commission cash out and spend (D-15.59)
    partner_identity: PartnerIdentity | None = None  # a partner's own identity check (D-15.145)
    books: Books | None = None  # the operator ledger (D-14.16)
    app_clients: AppClients | None = None  # token-to-app binding (D-14.19); None: off
    liabilities: Liabilities | None = None  # the liability desk (D-14.18)
    exposure: Exposure | None = None  # the exposure desk (D-14.32)
    cohorts: Cohorts | None = None  # the cohort alarm (D-14.33)
    evaluations: Evaluations | None = None  # reserve coverage: evaluations (D-14.20)
    reconciliations: Reconciliations | None = None  # processor statements (D-14.21)
    disputes: Disputes | None = None  # refunds and chargebacks (D-14.22)
    reserve: Reserve | None = None  # coverage states and moves (D-14.23)
    rails: Rails | None = None  # the rail of each payment method (D-14.24)
    receipts: Receipts | None = None  # manual payments, checked by two (D-14.24)
    transfers: Transfers | None = None  # payouts sent by hand (D-14.25)
    clusters: Clusters | None = None  # identity clusters (D-14.27)
    corrections: Corrections | None = None  # bad-price corrections (D-14.4)
    classes: ClassStore | None = None  # trader classes (D-14.5)
    daily_classes: Classes | None = None  # the daily classing job's view (D-14.28)
    request_rate: RequestRate | None = None  # order request limit (D-14.31)
    scaling: Scaling | None = None  # scaling steps (D-14.8)
    client_ip_header: str | None = None  # set by a trusted proxy (X-Forwarded-For), else None
    edge: EdgeLimit | None = None  # requests per client address (D-15.116)
    streams: StreamSlots | None = None  # open account streams per login (D-15.134)
    didit_webhook_secret: str | None = None
    sandbox: bool = False  # sandbox payments endpoint; never in production
    country_header: str | None = None  # set by a trusted proxy (GeoIP), else None
    latitude_header: str | None = None  # the client's rough place, by the proxy (D-14.35)
    longitude_header: str | None = None
    sign_ins: SignIns | None = None  # account sharing (D-14.35)
    stale: StalePrice | None = None  # stale price detector (D-14.36)
    feeds: FeedSource | None = None  # main and backup price providers (AC24)
    subscribers: Subscribers | None = None  # newsletter consents (AC25)
    newsletter: Newsletter | None = None  # newsletter campaigns (D-15.2)
    marketing: Marketing | None = None  # marketing messages and choices (D-15.54)
    reviews: ReviewRequests | None = None  # review requests (D-15.56, D-15.57)
    unpaid: UnpaidReminders | None = None  # unpaid order reminder (D-15.61)
    api_tokens: ApiTokens | None = None  # personal tokens of the trader API (D-15.65)
    api_throttle: Throttle = field(default_factory=Throttle)  # per token and minute
    partners: Partners | None = None  # partner quality report and commission stop (D-15.62)
    captcha: Verifier = turnstile  # captcha verification (AC22)
    erasures: Erasures | None = None  # erasure of personal data (AC27, D-15.5)
    incidents: Incidents | None = None  # incident records (M30, D-15.102)
    claims: Claims | None = None  # live figures and testimonials (AC09, D-15.6)
    proof: PaidPayouts | None = None  # payout times on the proof page (D-15.45)
    transparency: TransparencyRecords | None = None  # monthly report on it (D-15.47)
    images: SiteImages | None = None  # images uploaded for the website (AC17, D-15.41)
    support: Support | None = None  # tickets, disputes and appeals (AC21, D-15.7)
    statements: Statements | None = None  # the weekly account statement (D-15.10)
    preferences: Preferences | None = None  # time zone and notice choices (D-15.75)
    push: Pushes | None = None  # browser notifications (AC12, D-15.42)
    inbox: Inbox | None = None  # the portal's notification bell (D-15.89)
    staff_push: StaffPushes | None = None  # the same for staff (AC12, D-15.43)
    accounts: AccountList | None = None  # the trading accounts list
    vault: Vault = field(default_factory=Vault.from_env)  # method secrets (AC14)
    seal: Seal | None = None  # certificates' verification codes (D-15.26)
    clock: Callable[[], int] = now_ms
    today: Callable[[], date] = _today
    new_id: Callable[[], str] = lambda: uuid.uuid4().hex
    wait_s: float = 5.0
    price_source: str = "synthetic"  # "synthetic" or "twelve_data": named beside prices
    stream_poll_s: float = 0.5  # how often a stream looks for changes
    stream_max_s: float = 300.0  # a stream ends then (an access token lasts 5 minutes)


# shown beside every chart and price table. Twelve Data's attribution
# guidelines: "Data provided by Twelve Data", with "Twelve Data" a followed
# (dofollow) link to https://twelvedata.com/ near the data, in each section.
ATTRIBUTION: dict[str, dict[str, str | None]] = {
    "synthetic": {"text": "Synthetic prices (development)", "link": None, "url": None},
    "twelve_data": {
        "text": "Data provided by Twelve Data",
        "link": "Twelve Data",
        "url": "https://twelvedata.com/",
    },
}


# --- request bodies -----------------------------------------------------------------


def header_country(headers: Mapping[str, str], name: str | None) -> str | None:
    """The visitor's country from the proxy's GeoIP header, when one is
    named: two letters (ISO 3166-1 alpha-2, upper case), else None. Never
    a free text (audit pass 3, D05): the proxy must set or remove the
    header itself, or a client could choose its own."""
    if name is None:
        return None
    raw = (headers.get(name) or "").strip().upper()
    return raw if re.fullmatch(r"[A-Z]{2}", raw) else None
