"""Request bodies: every one refuses unknown fields and floats."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StringConstraints

from propfirm.api.deps import ID_PATTERN
from propfirm.customers.marketing import BODY_MAX as MARKETING_BODY_MAX
from propfirm.customers.marketing import TITLE_MAX as MARKETING_TITLE_MAX
from propfirm.customers.sources import MAX_TEXT, Landing, landing
from propfirm.customers.support import Category, DisputeOutcome
from propfirm.settings.notices import (
    BODY_MAX,
    SUBJECT_MAX,
    WRAPPER_MAX,
)


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class TodoNoteBody(_Body):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    due_at: Annotated[int | None, Field(ge=0)] = None


class OrderBody(_Body):
    symbol: str
    side: Literal["buy", "sell"]
    type: Literal["market", "limit", "stop"]
    volume: StrictInt
    level: StrictInt | None = None
    stop_loss: StrictInt | None = None
    take_profit: StrictInt | None = None
    order_id: Annotated[str, StringConstraints(pattern=ID_PATTERN)] | None = None


class TrailingEntryBody(_Body):
    """A trailing buy or sell: distance and step in whole points (>= 1; the
    engine rejects smaller values with a recorded reason)."""

    symbol: str
    side: Literal["buy", "sell"]
    volume: StrictInt
    distance: StrictInt
    step: StrictInt
    order_id: Annotated[str, StringConstraints(pattern=ID_PATTERN)] | None = None


class TrailingStopBody(_Body):
    distance: StrictInt
    step: StrictInt
    order_id: Annotated[str, StringConstraints(pattern=ID_PATTERN)] | None = None


EventId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]


Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


Currency = Literal["AUD", "CAD", "CHF", "EUR", "GBP", "JPY", "NZD", "USD"]  # = CURRENCIES


class NewsReasonBody(_Body):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class ManualNewsBody(NewsReasonBody):
    event_id: EventId
    title: Title
    scope: Literal["currency", "oil_inventory"]
    currency: Currency | None = None
    ts: StrictInt  # the release time, ms UTC


class PublishedNewsBody(NewsReasonBody):
    event_id: EventId
    title: Title
    currency: Currency


class ClassBody(_Body):
    cls: Annotated[Literal["A", "B", "C", "D"], Field(alias="class")]
    reason: Annotated[str, StringConstraints(min_length=3, max_length=500)]


class SubscribeBody(_Body):
    email: Annotated[str, StringConstraints(min_length=3, max_length=320)]
    source: Annotated[str, StringConstraints(min_length=1, max_length=20)]
    version: Annotated[str, StringConstraints(min_length=12, max_length=12)]
    captcha: Annotated[str, StringConstraints(max_length=2_048)] | None = None


class ExtensionBody(_Body):
    enabled: bool
    public_id: Annotated[str, StringConstraints(max_length=100)]
    reason: Reason


class CampaignBody(_Body):
    subject: Annotated[str, StringConstraints(min_length=3, max_length=200)]
    body: Annotated[str, StringConstraints(min_length=10, max_length=50_000)]


class TestimonialBody(_Body):
    quote: Annotated[str, StringConstraints(min_length=1, max_length=600)]
    consent: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{12}$")]


class TicketFileBody(_Body):
    name: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    # base64 of at most 4 MiB
    data: Annotated[str, StringConstraints(min_length=4, max_length=5_592_408)]


TicketFiles = Annotated[list[TicketFileBody], Field(max_length=3)]


class SiteImageBody(_Body):
    """An image for the website (rule AC17): its name and its bytes in
    base64, at most 2 MiB (D-15.41)."""

    name: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    data: Annotated[str, StringConstraints(min_length=4, max_length=2_796_204)]


TicketText = Annotated[str, StringConstraints(min_length=1, max_length=5000)]


class TicketBody(_Body):
    category: Category
    subject: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    body: TicketText
    acc: Annotated[str, StringConstraints(pattern=r"^ACC[0-9]{8}$")] | None = None
    po: Annotated[str, StringConstraints(pattern=r"^PO[0-9]{8}$")] | None = None
    files: TicketFiles = []


class TicketReplyBody(_Body):
    body: TicketText
    files: TicketFiles = []


class AppealBody(_Body):
    reason: TicketText


class TicketDecisionBody(_Body):
    outcome: DisputeOutcome
    rationale: TicketText


class ErasureBody(_Body):
    cif: Annotated[str, StringConstraints(pattern=r"^CIF[0-9]{8}$")]
    reason: Annotated[str, StringConstraints(min_length=3, max_length=500)]


class ErasureDecisionBody(_Body):
    decision: Literal["approve", "reject", "cancel"]
    reason: Annotated[str, StringConstraints(min_length=3, max_length=500)]


class MarketingBody(_Body):
    title: Annotated[str, StringConstraints(min_length=3, max_length=MARKETING_TITLE_MAX)]
    body: Annotated[str, StringConstraints(min_length=10, max_length=MARKETING_BODY_MAX)]
    link: Annotated[str, StringConstraints(max_length=40)]  # one of marketing.LINKS


class ReviewAnswerBody(_Body):
    answer: Literal["opened", "dismissed"]


class ReviewChoiceBody(_Body):
    wanted: StrictBool


class MarketingChoiceBody(_Body):
    channel: Literal["notice", "push", "email"]
    on: StrictBool
    version: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{12}$")]


class CampaignDecisionBody(_Body):
    decision: Literal["approve", "reject", "cancel"]
    reason: Annotated[str, StringConstraints(max_length=500)] | None = None


class TokenBody(_Body):
    token: Annotated[str, StringConstraints(min_length=10, max_length=100)]


class ClearBody(_Body):
    reason: Annotated[str, StringConstraints(min_length=3, max_length=500)]


class CorrectionBody(_Body):
    symbol: Annotated[str, StringConstraints(min_length=3, max_length=20)]
    price_seq: Annotated[int, Field(ge=1)]
    good_price: Annotated[int, Field(ge=1)]  # points, at the symbol's digits
    reason: Annotated[str, StringConstraints(min_length=3, max_length=500)]


class LeaderboardBody(_Body):
    visible: StrictBool


class StatementChoiceBody(_Body):
    wanted: StrictBool


class TimeZoneBody(_Body):
    """An IANA time zone, or null for the browser's own (D-15.75)."""

    zone: Annotated[str, StringConstraints(min_length=1, max_length=64)] | None


class CertificateNameBody(_Body):
    """The name on my certificates (D-15.86)."""

    style: Literal["full", "short", "nickname"]
    nickname: Annotated[str, StringConstraints(max_length=64)] | None = None


class NoticeChoiceBody(_Body):
    kind: Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")]
    channel: Literal["email", "push"]
    on: StrictBool


class ApiTokenBody(_Body):
    """A new personal token for the trader API (D-15.65): its name."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class PushOnBody(_Body):
    endpoint: Annotated[str, StringConstraints(min_length=1, max_length=2048)]
    p256dh: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    auth: Annotated[str, StringConstraints(min_length=1, max_length=100)]


class PushOffBody(_Body):
    endpoint: Annotated[str, StringConstraints(min_length=1, max_length=2048)]


class CloseBody(_Body):
    volume: StrictInt | None = None


class StopsBody(_Body):
    stop_loss: StrictInt | None
    take_profit: StrictInt | None


class RegisterBody(_Body):
    full_name: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    date_of_birth: Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    residence_country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
    # a referrer's code (D-14.15); a refused one does not stop registration
    ref: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9]{8}$")] | None = None


class StatementBody(_Body):
    """A processor statement to reconcile (D-14.21), CSV text."""

    provider: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    covers: Literal["in", "out", "both"]
    period_from: StrictInt = Field(ge=0)
    period_to: StrictInt = Field(ge=0)
    filename: Annotated[str, StringConstraints(max_length=200)] = ""
    csv: Annotated[str, StringConstraints(min_length=1, max_length=1_000_000)]


class ExpenseBody(_Body):
    """An operating expense to post (D-14.16); a second member of staff approves."""

    category: Literal[
        "hosting",
        "market_data",
        "software",
        "identity_checks",
        "processor_fees",
        "legal",
        "marketing",
        "staff",
        "other",
    ]
    amount_cents: Annotated[int, Field(ge=1, le=10**12)]
    memo: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    paid: bool  # paid now (cash) or owed (payables)
    incurred_at: Annotated[int, Field(ge=0)]


_Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class RefundBody(_Body):
    """A refund on a paid order (D-14.22); a second member of staff decides."""

    amount_cents: Annotated[int, Field(ge=1, le=10**12)]
    reason: _Reason


class RefundDecision(_Body):
    approve: bool
    reason: _Reason


class ChargebackBody(_Body):
    """A chargeback the processor reported (D-14.22)."""

    amount_cents: Annotated[int, Field(ge=1, le=10**12)]
    fee_cents: Annotated[int, Field(ge=0, le=10**9)] = 0
    provider_case: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    reason: _Reason
    received_at: Annotated[int, Field(ge=0)]


class ChargebackDecision(_Body):
    outcome: Literal["won", "lost"]
    reason: _Reason


class PayoutRequestBody(_Body):
    """The withdrawal method a payout goes through (D-14.25)."""

    method: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")] | None = None


class TransferBody(_Body):
    """A payout sent by hand: the transaction that carried it (D-14.25)."""

    tx_ref: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class ReceiptBody(_Body):
    """Money seen for an order paid by hand (D-14.24)."""

    amount_cents: Annotated[int, Field(ge=1, le=10**12)]
    reference: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    received_at: Annotated[int, Field(ge=0)]


class ReceiptDecision(_Body):
    confirm: bool
    reason: _Reason


class ReserveMoveBody(_Body):
    """Owners' capital into the reserve, or surplus back to cash (D-14.23)."""

    kind: Literal["topup", "release"]
    amount_cents: Annotated[int, Field(ge=1, le=10**12)]
    reason: _Reason


class ReserveMoveDecision(_Body):
    approve: bool
    reason: _Reason


class ExpenseDecision(_Body):
    approve: bool
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class ClawbackBody(_Body):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class PartnerSwitchBody(_Body):
    """Why a partner's commission is stopped or resumed (D-15.62)."""

    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class ClawbackDecisionBody(_Body):
    approve: bool
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


PRODUCT_PATTERN = r"^[a-z][a-z0-9-]{0,30}$"


Percent = Annotated[str, StringConstraints(pattern=r"^(0|[1-9][0-9]*)(\.[0-9]+)?$")]


Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


CodeText = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9-]{3,32}$")]


class CodeBody(_Body):
    """A new discount code (D-14.14)."""

    code: CodeText
    discount_percent: Percent  # at most the highest any product allows
    expires_at: Annotated[int, Field(ge=0)] | None = None  # ms; none: no end
    max_uses: Annotated[int, Field(ge=1, le=1_000_000)] | None = None
    reason: Reason


class CodeSwitchBody(_Body):
    on: bool
    reason: Reason


class LandingBody(_Body):
    """The visit that led to an order, as the portal saw it (D-15.52). Any
    text is accepted and cleaned; a value that is not a short tag or host
    name is dropped, so a bad link never stops a purchase."""

    source: Annotated[str, StringConstraints(max_length=MAX_TEXT)] | None = None
    medium: Annotated[str, StringConstraints(max_length=MAX_TEXT)] | None = None
    campaign: Annotated[str, StringConstraints(max_length=MAX_TEXT)] | None = None
    referrer_host: Annotated[str, StringConstraints(max_length=MAX_TEXT)] | None = None

    def cleaned(self) -> Landing:
        return landing(self.source, self.medium, self.campaign, self.referrer_host)


def _landing(body: LandingBody | None) -> Landing | None:
    return None if body is None else body.cleaned()


class TrialBody(_Body):
    landing: LandingBody | None = None


class QuoteBody(_Body):
    """What an order would cost (D-15.77): the product, size, code and add-ons."""

    product_id: Annotated[str, StringConstraints(pattern=PRODUCT_PATTERN)]
    size_cents: StrictInt
    code: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9-]{3,32}$")] | None = None
    addons: Annotated[
        list[Annotated[str, StringConstraints(pattern=r"^[a-z0-9]{1,16}$")]],
        Field(max_length=3),
    ] = []


class PurchaseBody(_Body):
    product_id: Annotated[str, StringConstraints(pattern=PRODUCT_PATTERN)]
    size_cents: StrictInt
    method: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")] | None = None
    code: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9-]{3,32}$")] | None = None
    # D-13.18: add-on ids (split90, swing, swapfree), at most one of each
    addons: Annotated[
        list[Annotated[str, StringConstraints(pattern=r"^[a-z0-9]{1,16}$")]],
        Field(max_length=3),
    ] = []
    landing: LandingBody | None = None
    # D-15.59: pay the whole price with the partner's usable commission
    # (no method, no invoice)
    commission: StrictBool = False
    # D-15.80: the two checkout boxes were ticked (the portal sends True; the
    # order keeps it with the policy versions in force)
    consent: StrictBool = False


class CashoutBody(_Body):
    """A partner's commission cash out in USDT (D-15.59), in cents."""

    amount_cents: StrictInt


class DecisionBody(_Body):
    reason: Reason


DenialGround = Literal[
    "trading_rules", "prohibited_strategy", "identity", "payout_destination", "other"
]  # = payout_flow.DENIAL_GROUNDS


class PayoutDenialBody(_Body):
    # the written reason goes to the trader; the ground is counted in the
    # public monthly transparency report (D-15.47)
    reason: Reason
    ground: DenialGround


SidText = Annotated[str, StringConstraints(pattern=r"^(STF|APP)[0-9]{8}$")]


Login = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]  # a Keycloak id


Email = Annotated[str, StringConstraints(pattern=r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{1,63}$")]


Team = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


Role = Literal["support", "kyc", "risk", "payouts", "integrity", "product", "marketing", "it"]


Power = Literal["settings.view", "settings.change", "news.cancel"]  # = staff.model.POWERS


SectionLevel = Annotated[
    str,
    StringConstraints(pattern=r"^(support|kyc|risk|payouts|integrity|product|marketing|it):[0-3]$"),
]


class MemberBody(_Body):
    """A joiner: `tier` and `roles` are requested for them at once (each
    waits for its approver). An apprentice needs a T2 or T3 `mentor` and
    `ends_at` 3 to 6 months ahead; a contractor a `lead` (sponsor) and
    `ends_at`."""

    subject: Login
    name: Title
    email: Email | None = None
    kind: Literal["staff", "apprentice", "contractor"]
    team: Team | None = None
    lead: SidText | None = None
    mentor: SidText | None = None
    ends_at: StrictInt | None = None
    tier: StrictInt | None = None
    roles: list[Role] = []
    # a level per section [decided 6 Nov 2026], e.g. {"kyc": 2, "payouts": 1}
    sections: dict[Role, Annotated[int, Field(strict=True, ge=0, le=3)]] = {}
    reason: Reason


class MoveBody(_Body):
    team: Team | None = None
    lead: SidText | None = None
    reason: Reason


class GrantBody(_Body):
    """`value`: a tier 0 to 5 (tier, acting), a role, an admin power, or a
    section level "<section>:<0..3>" (level)."""

    sid: SidText
    grant: Literal["tier", "role", "power", "acting", "level"]
    value: StrictInt | Role | Power | SectionLevel
    starts_at: StrictInt | None = None
    ends_at: StrictInt | None = None
    reason: Reason


class MessageBody(_Body):
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class ReviewBody(_Body):
    decision: Literal["keep", "change"]  # change: revoke or adjust grants as well
    note: Reason


class TrainingBody(_Body):
    section: Role
    note: Reason  # what was assessed, e.g. "course and test passed, 86 %"


class ScreeningCheckBody(_Body):
    check: Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")]
    result: Literal["pass", "fail"]
    # the provider's or document's reference: never the report or the document
    reference: Annotated[
        str, StringConstraints(min_length=1, max_length=200, strip_whitespace=True)
    ]


class ScreeningDecisionBody(_Body):
    decision: Literal["approved", "rejected"]
    note: Reason


class ApprenticeProposalBody(_Body):
    """An apprentice's proposal on a live record [staff spec 5c]: a case
    note ({"text"}) or a case decision ({"outcome", "actions", "reason"})."""

    action: Literal["case.note", "case.decide"]
    target: Annotated[str, StringConstraints(pattern=r"^CAS[0-9]{8}$")]
    body: dict[str, Any]


class GraduateBody(_Body):
    """The new staff login (its own Keycloak user) of the graduate."""

    subject: Login
    email: Email | None = None
    reason: Reason


class WalletBody(_Body):
    address: Annotated[str, StringConstraints(min_length=34, max_length=42)]
    network: Literal["TRC20", "ERC20", "BEP20", "POLYGON"] = "TRC20"  # D-14.26


class AlertBody(_Body):
    cif: Annotated[str, StringConstraints(pattern=r"^CIF[0-9]{8}$")]
    acc: Annotated[str, StringConstraints(pattern=r"^ACC[0-9]{8}$")] | None = None
    kind: Literal["integrity", "fraud", "aml"]
    severity: Literal["low", "medium", "high"]
    reason: Reason
    evidence: dict[str, Any] = {}


class NoteBody(_Body):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class CaseAction(_Body):
    action: Literal["remove_profit", "void_account", "block_customer"]
    acc: Annotated[str, StringConstraints(pattern=r"^ACC[0-9]{8}$")] | None = None
    amount_cents: StrictInt | None = None


class CaseDecisionBody(_Body):
    outcome: Literal["cleared", "warning", "actioned"]
    actions: list[CaseAction] = []
    reason: Reason


class SignBody(_Body):
    full_name: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class SandboxKycBody(_Body):
    """Sandbox: the outcome to pretend; the identity defaults to the CIF's."""

    result: Literal["approved", "declined"]
    full_name: Annotated[str, StringConstraints(min_length=1, max_length=200)] | None = None
    date_of_birth: Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None = None
    document_country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2,3}$")] | None = None


class CountryGatingBody(_Body):
    country_gating: bool
    blocked_countries: list[Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]]
    reason: Reason


class UserFieldBody(_Body):
    name: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
    label: Annotated[str, StringConstraints(min_length=1, max_length=60)]
    type: Literal["text", "number", "email"] = "text"
    required: bool = True


class MethodBody(_Body):
    kind: Literal["payment", "withdrawal"]
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    adapter: str
    enabled: bool
    min_cents: Annotated[StrictInt, Field(ge=0)]
    max_cents: Annotated[StrictInt, Field(ge=0)]  # 0: no maximum
    fixed_charge_cents: Annotated[StrictInt, Field(ge=0)]
    percent_charge: Percent
    instructions: Annotated[str, StringConstraints(max_length=2_000)] = ""
    user_fields: list[UserFieldBody] = []
    reason: Reason


class SecretBody(_Body):
    value: Annotated[str, StringConstraints(min_length=1, max_length=4_000)]
    reason: Reason


class SiteSectionBody(_Body):
    fields: dict[str, Annotated[str, StringConstraints(max_length=300)]]
    items: list[dict[str, Annotated[str, StringConstraints(max_length=300)]]] = []
    reason: Reason


class NoticeTemplateBody(_Body):
    subject: Annotated[str, Field(min_length=1, max_length=SUBJECT_MAX)]
    body: Annotated[str, Field(min_length=1, max_length=BODY_MAX)]
    reason: Reason


class NoticeWrapperBody(_Body):
    text: Annotated[str, Field(min_length=1, max_length=WRAPPER_MAX)]
    reason: Reason


class OfferingBody(_Body):
    products_off: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=40)]], Field(max_length=50)
    ]
    sizes_off: Annotated[list[Annotated[int, Field(ge=1)]], Field(max_length=50)]
    # D-13.18; left out: the add-on switches stay as they are
    addons_off: (
        Annotated[list[Annotated[str, Field(min_length=1, max_length=16)]], Field(max_length=10)]
        | None
    ) = None
    reason: Reason


class SiteModeBody(_Body):
    maintenance: StrictBool
    registration_open: StrictBool
    reason: Reason


class SignInBody(_Body):
    # rule AC26 (D-15.44): the ways switched on; at least one
    on: Annotated[list[Annotated[str, Field(min_length=1, max_length=16)]], Field(max_length=3)]
    reason: Reason


class BrandBody(_Body):
    name: str
    ink: str
    pip: str
    paper: str
    font: str
    logo: str
    logo_on_dark: str
    reason: Reason


class LanguageBody(_Body):
    name: str
    native: str
    direction: str
    enabled: StrictBool
    # English text -> translation; an empty translation is left untranslated
    texts: dict[str, str]
    reason: Reason


class PriceFeedsBody(_Body):
    main: str
    backup: str
    reason: Reason


class TradingNoticeBody(_Body):
    config_version: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    effective_at: StrictInt
    # an optional note; the computed changes are the notice
    summary: Annotated[str, StringConstraints(strip_whitespace=True)] = ""
    reason: Reason


class PolicyPageBody(_Body):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    body: Annotated[str, StringConstraints(min_length=1, max_length=100_000)]
    reason: Reason


class AcceptPolicyBody(_Body):
    version: Annotated[int, Field(ge=1)]


class ImpactBody(_Body):
    impact: Literal["high", "medium", "low"]
    reason: Reason


class StandInBody(_Body):
    subject: Login | None  # the admin's Keycloak id; null ends the appointment
    until: Annotated[int, Field(ge=0)]  # UTC milliseconds
    reason: Reason


class StageLimitsBody(_Body):
    profit_target_percent: Percent | None  # null: no target (funded stages)
    daily_loss_percent: Percent
    max_loss_percent: Percent  # the drawdown limit
    max_loss_kind: Literal["static", "trailing", "trailing_eod"]
    # trailing kinds only; null keeps the stage's current switch
    floor_restarts_after_payout: bool | None = None
    floor_locks_at_start: bool | None = None
    reason: Reason
