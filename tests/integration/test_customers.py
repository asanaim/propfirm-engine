"""Registration, checkout and provisioning against PostgreSQL, Valkey and a
running engine, through the API with signed tokens."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import date
from fractions import Fraction
from typing import Any

import asyncpg
import httpx
import pytest
import valkey.asyncio as avalkey

from propfirm.api.app import Deps, create_app
from propfirm.api.system import SystemProbe
from propfirm.audit.store import AuditStore
from propfirm.audit.store import migrate as migrate_audit
from propfirm.customers.api_tokens import ApiTokens
from propfirm.customers.books import Books
from propfirm.customers.cases_store import CaseStore
from propfirm.customers.casework import Casework
from propfirm.customers.checkout import Checkout
from propfirm.customers.claims import Claims
from propfirm.customers.classes import Classes
from propfirm.customers.clusters import Clusters
from propfirm.customers.cohorts import Cohorts
from propfirm.customers.commission import Commission
from propfirm.customers.commission import Identity as CommissionIdentity
from propfirm.customers.corrections import Corrections
from propfirm.customers.detectors import Detectors
from propfirm.customers.directory import Reports, TraderDirectory
from propfirm.customers.disputes import Disputes
from propfirm.customers.documents import SANDBOX_KEY, Seal
from propfirm.customers.erasure import Erasures
from propfirm.customers.exposure import Exposure
from propfirm.customers.funding import Onboarding
from propfirm.customers.inbox import Inbox
from propfirm.customers.incidents import Incidents
from propfirm.customers.kyc import KycProvider, SandboxKyc
from propfirm.customers.liability import Liabilities
from propfirm.customers.lifecycle import Lifecycle
from propfirm.customers.lifecycle_store import ProgressionStore
from propfirm.customers.marketing import Marketing
from propfirm.customers.newsletter import Newsletter, SiteContact
from propfirm.customers.notifications import Notifications, NotificationStore, SandboxMailer
from propfirm.customers.onboarding_store import OnboardingStore
from propfirm.customers.partner_identity import PartnerIdentity
from propfirm.customers.partners import Partners
from propfirm.customers.payout_service import Payouts
from propfirm.customers.payout_store import PayoutStore
from propfirm.customers.preferences import Preferences
from propfirm.customers.proof import Proof
from propfirm.customers.providers import (
    PayoutProvider,
    SandboxPayments,
    SandboxPayouts,
    SandboxScreener,
)
from propfirm.customers.push import Pushes, PushStore, SettingsKeys
from propfirm.customers.rails import Rails, SandboxRail
from propfirm.customers.receipts import Receipts
from propfirm.customers.reconciliation import Reconciliations
from propfirm.customers.referrals import Referrals
from propfirm.customers.request_rate import RequestRate, SharedCounter
from propfirm.customers.reserve import Evaluations, Reserve, limits
from propfirm.customers.reviews import ReviewRequests
from propfirm.customers.risk_sync import RiskSync
from propfirm.customers.scaling import Scaling
from propfirm.customers.sign_ins import SignIns
from propfirm.customers.stale_price import StalePrice
from propfirm.customers.statements import Statements
from propfirm.customers.store import CustomerStore, migrate
from propfirm.customers.subscribers import Subscribers
from propfirm.customers.support import Support
from propfirm.customers.terms import terms_of
from propfirm.customers.transfers import Transfers, WithdrawalRails
from propfirm.customers.transparency import Transparency
from propfirm.customers.unpaid import UnpaidReminders
from propfirm.customers.webpush import SandboxPushSender
from propfirm.journal.stream import InputStreamWriter
from propfirm.market.types import PriceUpdate
from propfirm.policy import Policy, load_policy
from propfirm.rules.calendar import DEFAULT_NEWS_DIR, load_calendars
from propfirm.service.config import ServiceConfig
from propfirm.service.engine import run
from propfirm.service.feeder import now_ms
from propfirm.service.gateway import Gateway
from propfirm.service.live import LiveReader
from propfirm.service.projector import HistoryReader
from propfirm.service.reference import ReferenceReader
from propfirm.service.setup import setup_from_policy
from propfirm.settings.images import SiteImages
from propfirm.settings.methods import Vault
from propfirm.settings.newsdesk import NewsDesk, NewsStore
from propfirm.settings.service import Settings
from propfirm.settings.store import SettingsStore
from propfirm.staff.cutoff import Cutoffs, SandboxIdentity
from propfirm.staff.desk import ApprenticeDesk, StaffDesk, load_duties
from propfirm.staff.directory import Actor, Directory, Owner
from propfirm.staff.oversight import Oversight
from propfirm.staff.push import StaffPushes, StaffPushStore
from propfirm.staff.store import StaffStore
from tests.auth_rig import bearer, verifier

pytestmark = pytest.mark.integration

TODAY = date(2026, 10, 29)
ADULT = {"full_name": "Ada Trader", "date_of_birth": "1990-05-17", "residence_country": "DE"}
LITE_10K = {"product_id": "lite", "size_cents": 1_000_000}


def fake_nowpayments() -> httpx.AsyncClient:
    """NOWPayments' sandbox as far as the tests need it: each invoice gets
    the next id from 9001 (D-14.24)."""
    made = {"n": 9000}

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/invoice") and request.headers.get("x-api-key"):
            made["n"] += 1
            return httpx.Response(
                200, json={"id": made["n"], "invoice_url": f"https://pay.example/{made['n']}"}
            )
        return httpx.Response(401)

    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


@dataclass
class Platform:
    api: httpx.AsyncClient
    store: CustomerStore
    writer: InputStreamWriter
    live: LiveReader
    config: ServiceConfig
    settings: Settings
    lifecycle: Lifecycle
    engine: Callable[[], Awaitable[None]]  # start the engine (if stopped)
    stop_engine: Callable[[], Awaitable[None]]
    onboarding: Onboarding | None = None  # with funded=True
    cases: Casework | None = None
    payouts: Payouts | None = None
    notifications: Notifications | None = None
    mailer: SandboxMailer | None = None
    clock: Callable[[], int] = now_ms  # the API's clock; logins happen "now" on it
    staff: Directory | None = None
    desk: StaffDesk | None = None
    cutoffs: Cutoffs | None = None
    identity: SandboxIdentity | None = None
    oversight: Oversight | None = None
    audit: AuditStore | None = None
    scaling: Scaling | None = None  # scaling steps (D-14.8)
    referrals: Referrals | None = None  # the referral ledger (D-14.15)
    commission: Commission | None = None  # partner commission spend and cash out (D-15.59)
    books: Books | None = None  # the operator ledger (D-14.16)
    reserve: Reserve | None = None  # coverage states and moves (D-14.23)
    clusters: Clusters | None = None  # identity clusters (D-14.27)
    daily_classes: Classes | None = None  # the daily classing job (D-14.28)
    detectors: Detectors | None = None  # behaviour detectors (D-14.29)
    request_rate: RequestRate | None = None  # order request limit (D-14.31)
    exposure: Exposure | None = None  # the exposure desk (D-14.32)
    cohorts: Cohorts | None = None  # the cohort alarm (D-14.33)
    risk: RiskSync | None = None  # automatic risk limits to the engine (D-14.34)
    stale: StalePrice | None = None  # the stale price detector (D-14.36)
    statements: Statements | None = None  # the weekly account statement (D-15.10)
    newsletter: Newsletter | None = None  # newsletter campaigns (D-15.2)
    marketing: Marketing | None = None  # marketing messages and choices (D-15.54)
    reviews: ReviewRequests | None = None  # review request after a paid payout (D-15.56)
    unpaid: UnpaidReminders | None = None  # unpaid order reminder (D-15.61)
    api_tokens: ApiTokens | None = None  # the trader API's personal tokens (D-15.65)
    partners: Partners | None = None  # partner quality report and commission stop (D-15.62)
    push: Pushes | None = None  # browser notifications (AC12, D-15.42)
    push_sender: SandboxPushSender | None = None  # what push would have sent
    staff_push: StaffPushes | None = None  # the Office's browser notifications (D-15.43)
    disputes: Disputes | None = None  # refunds and chargebacks (D-14.22)

    async def call(
        self,
        method: str,
        url: str,
        user: str = "u1",
        body: object = None,
        roles: tuple[str, ...] = ("trader",),
        *,
        mfa: bool = True,
        login_age_s: int = 0,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        auth_time = self.clock() // 1000 - login_age_s
        sent = bearer(user, roles, mfa=mfa, auth_time=auth_time) | (headers or {})
        return await self.api.request(method, url, json=body, headers=sent)


async def fake_captcha(secret: str, token: str, remote_ip: str | None) -> bool:
    """Turnstile in tests (AC22): the token "good" passes with secret "s3"."""
    return secret == "s3" and token == "good"  # pragma: allowlist secret


@asynccontextmanager
async def platform(
    database_url: str,
    valkey_url: str,
    schema: str,
    policy: Policy | None = None,
    *,
    sandbox: bool = True,
    wait_s: float = 5.0,
    start_engine: bool = True,
    funded: bool = False,
    kyc: KycProvider | None = None,
    didit_webhook_secret: str | None = None,
    clock: Callable[[], int] = now_ms,
    payout_provider: PayoutProvider | None = None,
    owners: Sequence[Owner] = (),
    legacy_roles: bool = True,
    screening: bool = False,
    audit: bool = False,
    trading_hours: bool = False,
    short_holds: bool = False,
    commission_identity: CommissionIdentity | None = None,
) -> AsyncIterator[Platform]:
    """`funded`: funded orders wait for funded onboarding (sandbox identity
    check), as the API process runs it; otherwise they open at payment.
    `screening`: the pre-employment screening gate (on in the shipped policy;
    off here unless a test is about it, so staff tests need not screen).
    `trading_hours`: the shipped trading hours; off here unless a test is
    about them, because these tests run on the real clock and a weekend
    run would find forex closed.
    `short_holds`: the shipped short-hold review of payouts (step 1, line 8);
    off here unless a test is about it.
    `commission_identity`: the identity checks commission cash out reads
    (D-15.59); the onboarding record unless a test stands one in."""
    policy = policy or load_policy()
    policy = replace(policy, staff=replace(policy.staff, screening_required=screening))
    if not short_holds:  # these tests' trades close within seconds; off unless tested
        policy = replace(policy, payouts=replace(policy.payouts, short_hold_share_percent=0))
    if not trading_hours:
        always = tuple(replace(i, hours=None) for i in policy.trading.instruments)
        policy = replace(policy, trading=replace(policy.trading, instruments=always))
    config = ServiceConfig(
        database_url=database_url,
        valkey_url=valkey_url,
        schema=schema,
        read_schema=f"{schema}_r",
        customer_schema=f"{schema}_c",
        settings_schema=f"{schema}_s",
        staff_schema=f"{schema}_st",
        audit_schema=f"{schema}_au",
        stream=f"test:inputs:{uuid.uuid4().hex}",
        block_ms=50,
        publish_ms=1,
    )
    client = avalkey.Valkey.from_url(valkey_url)
    pool = await asyncpg.create_pool(database_url, min_size=1, max_size=4)
    writer = InputStreamWriter(client, config.stream)
    gateway = Gateway(writer, pool, config.schema)
    store = await CustomerStore.open(pool, config.customer_schema)
    records = await SettingsStore.open(pool, config.settings_schema)
    settings = Settings(policy, records, gateway, wait_s, proposals=records)
    store.use_notices(settings)
    onboardings = OnboardingStore(pool, config.customer_schema)
    cases = Casework(
        CaseStore(pool, config.customer_schema, config.schema), store, settings, gateway, wait_s
    )
    live = LiveReader(client, config.live_prefix)
    checkout = Checkout(
        store,
        settings,
        SandboxPayments(),
        SandboxScreener(),
        gateway,
        wait_s,
        funded=onboardings if funded else None,
        cases=cases,
        live=live,
    )
    reserve_box: list[Reserve] = []

    async def funded_held() -> bool:
        return bool(reserve_box) and limits(await reserve_box[0].state()).funded_queue

    onboarding = (
        Onboarding(
            onboardings,
            store,
            settings,
            kyc or SandboxKyc(),
            SandboxScreener(),
            gateway,
            checkout,
            sandbox=sandbox,
            wait_s=wait_s,
            cases=cases,
            held=funded_held,
        )
        if funded
        else None
    )
    lifecycle = Lifecycle(
        ProgressionStore(pool, config.customer_schema, config.schema),
        settings,
        gateway,
        wait_s,
        cases=cases,
    )
    mailer = SandboxMailer()
    notifications = Notifications(NotificationStore(pool, config.customer_schema), mailer)
    scaling = Scaling(pool, config.customer_schema, settings, live, gateway, wait_s)
    referrals = Referrals(pool, config.customer_schema, settings)
    books = Books(pool, config.customer_schema, settings)
    payout_store = PayoutStore(pool, config.customer_schema)
    payout_store.use_notices(settings)
    payouts = Payouts(
        payout_store,
        store,
        live,
        settings,
        gateway,
        payout_provider or SandboxPayouts(),
        identity=onboardings,
        cases=cases,
        history=HistoryReader(pool, config.read_schema),
        scaling=scaling,
        withdrawals=WithdrawalRails(settings, pool, config.customer_schema, sandbox=sandbox),
        wait_s=wait_s,
    )
    # D-15.145: as the API process builds it
    partner_identity = PartnerIdentity(
        onboardings, store, settings, onboarding.kyc if onboarding else None, cases=cases
    )
    if onboarding is not None:
        onboarding.on_result(partner_identity.result)
    commission = Commission(
        pool,
        config.customer_schema,
        settings,
        store,
        payout_store,
        payout_provider or SandboxPayouts(),
        SandboxScreener(),
        identity=partner_identity if commission_identity is None else commission_identity,
    )
    staff = Directory(
        await StaffStore.open(pool, config.staff_schema),
        settings,
        owners,
        legacy_roles=legacy_roles,
    )
    await staff.bootstrap(clock())
    desk = StaffDesk(pool, config.staff_schema, load_duties())
    cohorts = Cohorts(pool, config.customer_schema, config.read_schema, settings, cases, desk, live)
    payouts.cohorts = cohorts
    sign_ins = SignIns(pool, config.customer_schema, settings, store, cases)
    payouts.step_ups = sign_ins
    newsletter = Newsletter(
        pool,
        config.customer_schema,
        settings,
        mailer,
        "https://pipridge.test",
        SiteContact(settings),
    )
    marketing = Marketing(pool, config.customer_schema, settings, "https://pipridge.test")
    reviews = ReviewRequests(pool, config.customer_schema, settings)
    unpaid = UnpaidReminders(pool, config.customer_schema, store, settings)
    api_tokens = ApiTokens(pool, config.customer_schema)
    partners = Partners(pool, config.customer_schema)
    claims = Claims(pool, config.customer_schema)
    support = Support(pool, config.customer_schema, settings, live)
    statements = Statements(pool, config.customer_schema, live, settings)
    push_sender = SandboxPushSender()
    erasures = Erasures(pool, config.customer_schema, settings, live)
    stale = StalePrice(
        pool,
        config.customer_schema,
        config.read_schema,
        settings,
        ReferenceReader(client, f"{config.live_prefix}:reference"),
        cases,
        store,
    )
    clusters = Clusters(pool, config.customer_schema, config.read_schema, cases)
    request_rate = RequestRate(
        pool, config.customer_schema, settings, cases, SharedCounter(client, config.customer_schema)
    )
    detectors = Detectors(
        pool, config.customer_schema, config.read_schema, settings, clusters, cases
    )
    daily_classes = Classes(pool, config.customer_schema, config.read_schema, settings, live, store)
    liabilities = Liabilities(pool, config.customer_schema, payouts, live, clusters)
    evaluations = Evaluations(pool, config.customer_schema, live)
    reserve = Reserve(pool, config.customer_schema, settings, books, liabilities, evaluations, desk)
    exposure = Exposure(
        pool,
        config.customer_schema,
        settings,
        live,
        HistoryReader(pool, config.read_schema),
        payouts,
        reserve,
        desk,
    )
    reserve_box.append(reserve)
    vault = Vault(bytes(range(32)))  # a fixed test key
    rails = Rails(
        settings, vault, fake_nowpayments(), "http://t", sandbox=sandbox, default=SandboxRail()
    )
    identity = SandboxIdentity()
    cutoffs = Cutoffs(staff.store, identity, desk)
    oversight = Oversight(pool, config.staff_schema, config.customer_schema, staff.store, desk)
    trail = None
    if audit:
        async with pool.acquire() as conn:
            await migrate_audit(conn, config.audit_schema)
        trail = AuditStore(pool, config.audit_schema)
    deps = Deps(
        live=live,
        history=HistoryReader(pool, config.read_schema),
        gateway=gateway,
        verifier=verifier(),
        customers=store,
        leaderboard=store,
        codes=store,
        referrals=referrals,
        commission=commission,
        partner_identity=partner_identity,
        books=books,
        liabilities=liabilities,
        evaluations=evaluations,
        reserve=reserve,
        rails=rails,
        transfers=Transfers(pool, config.customer_schema),
        clusters=clusters,
        daily_classes=daily_classes,
        request_rate=request_rate,
        exposure=exposure,
        cohorts=cohorts,
        sign_ins=sign_ins,
        stale=stale,
        newsletter=newsletter,
        marketing=marketing,
        reviews=reviews,
        unpaid=unpaid,
        api_tokens=api_tokens,
        partners=partners,
        captcha=fake_captcha,
        erasures=erasures,
        incidents=Incidents(pool, config.customer_schema),
        claims=claims,
        proof=Proof(pool, config.customer_schema),
        transparency=Transparency(pool, config.customer_schema),
        support=support,
        statements=statements,
        preferences=Preferences(pool, config.customer_schema),
        inbox=Inbox(pool, config.customer_schema),
        push=Pushes(
            PushStore(pool, config.customer_schema),
            SettingsKeys(settings, vault),
            push_sender,
            "https://pipridge.test",
        ),
        staff_push=StaffPushes(
            StaffPushStore(pool, config.staff_schema),
            SettingsKeys(settings, vault),
            push_sender,
            "https://pipridge.test",
            lambda subject, at: staff.access(Actor(subject), at),
        ),
        accounts=store,
        subscribers=Subscribers(
            pool, config.customer_schema, settings, mailer, "https://pipridge.test"
        ),
        latitude_header="X-Latitude",
        longitude_header="X-Longitude",
        receipts=Receipts(pool, config.customer_schema, checkout, rails),
        vault=vault,
        seal=Seal(SANDBOX_KEY),  # certificates' codes (D-15.26)
        reconciliations=Reconciliations(pool, config.customer_schema),
        disputes=Disputes(
            pool,
            config.customer_schema,
            gateway,
            live,
            cases,
            referrals,
            wait_s=wait_s,
            notices=settings,
        ),
        classes=store,
        scaling=scaling,
        corrections=Corrections(
            pool, config.customer_schema, config.schema, config.read_schema, gateway, wait_s
        ),
        checkout=checkout,
        policy=settings,
        settings=settings,
        images=SiteImages(pool, config.settings_schema),
        lifecycle=lifecycle,
        onboarding=onboarding,
        cases=cases,
        payouts=payouts,
        traders=TraderDirectory(pool, config.customer_schema),
        reports=Reports(pool, config.customer_schema),
        sales_sources=store,
        system=SystemProbe(pool, client, 1_000, "test-build", live.head),
        staff=staff,
        desk=desk,
        cutoffs=cutoffs,
        apprentices=ApprenticeDesk(pool, config.staff_schema),
        oversight=oversight,
        news=NewsDesk(
            load_calendars(DEFAULT_NEWS_DIR), NewsStore(pool, config.settings_schema), gateway
        ),
        didit_webhook_secret=didit_webhook_secret,
        sandbox=sandbox,
        country_header="X-Country",
        audit=trail,
        client_ip_header="X-Forwarded-For",
        today=lambda: TODAY,
        clock=clock,
        wait_s=wait_s,
    )
    api = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(deps)), base_url="http://t"
    )
    stop = asyncio.Event()
    task: asyncio.Task[Any] | None = None

    async def engine() -> None:
        nonlocal task, stop
        if task is None:
            stop = asyncio.Event()
            in_force = await settings.current()  # what the engine service reads at start
            task = asyncio.create_task(run(config, setup_from_policy(in_force), stop, in_force))

    async def stop_engine() -> None:
        nonlocal task
        if task is not None:
            stop.set()
            await asyncio.wait_for(task, timeout=10)
            task = None

    if start_engine:
        await engine()
    try:
        yield Platform(
            api,
            store,
            writer,
            live,
            config,
            settings,
            lifecycle,
            engine,
            stop_engine,
            onboarding,
            cases,
            payouts,
            notifications,
            mailer,
            clock,
            staff,
            desk,
            cutoffs,
            identity,
            oversight,
            trail,
            scaling=scaling,
            statements=statements,
            referrals=referrals,
            commission=commission,
            reserve=reserve,
            clusters=clusters,
            books=books,
            daily_classes=daily_classes,
            detectors=detectors,
            request_rate=request_rate,
            exposure=exposure,
            cohorts=cohorts,
            risk=RiskSync(pool, config.customer_schema, settings, exposure, gateway),
            stale=stale,
            newsletter=newsletter,
            marketing=marketing,
            reviews=reviews,
            unpaid=unpaid,
            api_tokens=api_tokens,
            partners=partners,
            push=deps.push,
            push_sender=push_sender,
            staff_push=deps.staff_push,
            disputes=deps.disputes,
        )
    finally:
        await stop_engine()
        await api.aclose()
        async with pool.acquire() as conn:
            schemas = (
                config.read_schema,
                config.customer_schema,
                config.settings_schema,
                config.staff_schema,
                config.audit_schema,
            )
            for s in schemas:
                await conn.execute(f"DROP SCHEMA IF EXISTS {s} CASCADE")
        await pool.close()
        await client.delete(config.stream)
        async for key in client.scan_iter(f"{config.live_prefix}:*"):
            await client.delete(key)
        await client.aclose()


async def eventually(check: Callable[[], Awaitable[Any]], timeout: float = 5.0) -> Any:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        value = await check()
        if value:
            return value
        if loop.time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.02)


def test_register_buy_pay_and_trade(database_url: str, valkey_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema) as p:
            assert (await p.call("GET", "/me")).status_code == 404  # not registered yet
            created = await p.call("POST", "/me", body=ADULT)
            assert created.status_code == 201, created.text
            assert created.json()["cif"] == "CIF00000001"
            assert (await p.call("POST", "/me", body=ADULT)).status_code == 409

            await p.store.add_code("WELCOME10", Fraction(1, 10), now_ms())
            no_code = await p.call("POST", "/orders", body={**LITE_10K, "code": "WELCOME10"})
            assert no_code.status_code == 422  # D-13.17: no codes on Lite 10K
            lite_25k = {**LITE_10K, "size_cents": 2_500_000}
            bought = await p.call("POST", "/orders", body={**lite_25k, "code": "WELCOME10"})
            assert bought.status_code == 201, bought.text
            order = bought.json()
            assert (order["ord"], order["price_cents"], order["status"]) == (
                "ORD00000001",
                9_810,  # Lite 25K $109 (product line v1) less 10 %
                "pending",
            )
            assert (order["discount_kind"], order["discount_percent"]) == ("code", "10")
            assert (await p.call("GET", f"/orders/{order['ord']}", "u2")).status_code == 404

            paid = await p.call("POST", order["pay_url"])
            assert paid.json()["status"] == "provisioned", paid.text
            acc = paid.json()["acc"]
            assert acc == "ACC00000001"
            again = await p.call("POST", order["pay_url"])  # a repeated payment notice
            assert again.json()["status"] == "provisioned" and again.json()["acc"] == acc

            me = (await p.call("GET", "/me")).json()
            assert [a["acc"] for a in me["accounts"]] == [acc]
            assert me["accounts"][0]["rsv_id"] == "lite-s1-v3"

            t = now_ms()
            await p.writer.publish(PriceUpdate("EUR/USD", 1, t, t, 110_000))
            await eventually(lambda: p.live.account(acc))
            # the accounts list's tabs read every account's state at once (D-15.73)
            states = (await p.call("GET", "/me/accounts/states")).json()
            assert states == [
                {
                    "acc": acc,
                    "status": "active",
                    "balance_cents": 2_500_000,
                    "equity_cents": 2_500_000,
                    "initial_balance_cents": 2_500_000,
                }
            ]
            assert (await p.call("GET", "/me/accounts/states", "u2")).status_code == 404
            trade = {"symbol": "EUR/USD", "side": "buy", "type": "market", "volume": 10}
            placed = await p.call("POST", f"/accounts/{acc}/orders", body=trade)
            assert placed.json()["status"] == "done", placed.text
            assert (await p.call("POST", f"/accounts/{acc}/orders", "u2", trade)).status_code == 404

            second = (await p.call("POST", "/orders", body=LITE_10K)).json()  # nothing paid yet
            # K4 (12 Nov 2026): no repeat discount, the list price
            assert second["discount_kind"] == "none" and second["price_cents"] == 5_500
            reused = await p.call("POST", "/orders", body={**lite_25k, "code": "WELCOME10"})
            assert reused.status_code == 409  # D-15.78: a code once per trader
            await p.store.add_code("SPRING10", Fraction(1, 10), now_ms())
            coded = await p.call("POST", "/orders", body={**lite_25k, "code": "SPRING10"})
            assert coded.status_code == 422  # a fresh code: codes are for first accounts only

    asyncio.run(scenario())


def test_registration_refusals(database_url: str, valkey_url: str, pg_schema: str) -> None:
    policy = load_policy()
    gated = replace(policy, access=replace(policy.access, country_gating=True))

    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, gated, start_engine=False) as p:
            minor = {**ADULT, "date_of_birth": "2008-10-30"}  # 18 tomorrow
            refused = await p.call("POST", "/me", "teen", minor)
            assert refused.status_code == 403
            assert "age:17<18" in refused.json()["detail"]["message"]
            bd = await p.call("POST", "/me", "bd", {**ADULT, "residence_country": "BD"})
            assert bd.status_code == 403 and "declared:BD" in bd.text
            via_ip = await p.api.post(
                "/me", json=ADULT, headers={**bearer("ip"), "X-Country": "IN"}
            )
            assert via_ip.status_code == 403 and "ip:IN" in via_ip.text
            assert (await p.call("GET", "/me", "teen")).status_code == 404  # no CIF made
            events = await p.store.events("bd")
            assert [e["kind"] for e in events] == ["registration_refused"]
            assert events[0]["detail"]["reasons"] == ["declared:BD"]
            fine = await p.call("POST", "/me", "de", ADULT)
            assert fine.status_code == 201

    asyncio.run(scenario())


def test_gating_off_admits_every_country(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, start_engine=False) as p:
            bd = await p.call("POST", "/me", "bd", {**ADULT, "residence_country": "BD"})
            assert bd.status_code == 201  # the shipped policy has country_gating = false

    asyncio.run(scenario())


def test_screening_hit_blocks_the_customer(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, start_engine=False) as p:
            await p.call("POST", "/me", body={**ADULT, "full_name": "Sanctioned Person"})
            first = await p.call("POST", "/orders", body=LITE_10K)
            assert first.status_code == 403 and first.json()["detail"]["code"] == "screening"
            again = await p.call("POST", "/orders", body=LITE_10K)
            assert again.json()["detail"]["code"] == "blocked"
            assert (await p.call("GET", "/me")).json()["status"] == "blocked"

    asyncio.run(scenario())


def test_payment_while_the_engine_is_down_is_provisioned_later(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(
            database_url, valkey_url, pg_schema, wait_s=0.3, start_engine=False
        ) as p:
            await p.call("POST", "/me", body=ADULT)
            order = (await p.call("POST", "/orders", body=LITE_10K)).json()
            paid = (await p.call("POST", order["pay_url"])).json()
            assert (paid["status"], paid["acc"]) == ("paid", "ACC00000001")  # no engine answer
            await p.engine()
            # the engine is up once it has opened the account from the stored
            # input; then the retry's answer comes within wait_s on a slow runner
            await eventually(lambda: p.live.account("ACC00000001"))
            checkout = p.api._transport.app.state.deps.checkout  # type: ignore[attr-defined]
            assert await checkout.reconcile(now_ms()) == 1
            done = (await p.call("GET", f"/orders/{order['ord']}")).json()
            assert (done["status"], done["acc"]) == ("provisioned", "ACC00000001")
            kinds = [e.kind for e in await p.store.order_history(order["ord"])]
            assert kinds == [  # the unanswered attempt and the retry are both on record
                "created",
                "invoiced",
                "paid",
                "account_assigned",
                "provision_attempted",
                "provision_attempted",
                "provisioned",
            ]

    asyncio.run(scenario())


def test_sandbox_payments_are_off_unless_enabled(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(
            database_url, valkey_url, pg_schema, sandbox=False, start_engine=False
        ) as p:
            await p.call("POST", "/me", body=ADULT)
            order = (await p.call("POST", "/orders", body=LITE_10K)).json()
            assert (await p.call("POST", order["pay_url"])).status_code == 404

    asyncio.run(scenario())


def test_migrations_run_once(database_url: str, pg_schema: str) -> None:
    async def scenario() -> None:
        schema = f"{pg_schema}_m"
        conn = await asyncpg.connect(database_url)
        try:
            assert await migrate(conn, schema) == list(range(1, 63))
            assert await migrate(conn, schema) == []
        finally:
            await conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
            await conn.close()

    asyncio.run(scenario())


def test_an_order_keeps_its_terms(database_url: str, pg_schema: str) -> None:
    """Rule AC03: written once, never changed, and back-filled once."""

    async def go() -> None:
        pool = await asyncpg.create_pool(database_url)
        try:
            store = await CustomerStore.open(pool, pg_schema)
            policy = load_policy()
            lite = policy.product("lite")
            cif = await store.register(
                "sub-terms", "t@example.com", "T", date(1990, 1, 1), "DE", 1, {}
            )
            order = await store.create_order(
                cif.cif,
                "lite",
                1_000_000,
                100,
                "none",
                Fraction(0),
                None,
                100,
                "lite-s1-v3",
                "sandbox",
                2,
            )
            assert await store.terms(order.ord) is None
            assert await store.backfill_terms(policy, 3) == 1
            assert await store.terms(order.ord) == terms_of(policy, lite)
            changed = replace(policy, payouts=replace(policy.payouts, interval_days=90))
            assert await store.backfill_terms(changed, 4) == 0
            assert await store.terms(order.ord) == terms_of(policy, lite)
            with pytest.raises(asyncpg.RaiseError):
                await pool.execute(f"UPDATE {pg_schema}.order_terms SET recorded_at = 9")
        finally:
            await pool.close()

    asyncio.run(go())


def test_a_quote_prices_like_checkout_and_places_nothing(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    """`POST /me/quote` (D-15.77): the checkout's own price, code and offer
    checks, with no order placed."""

    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, start_engine=False) as p:
            await p.call("POST", "/me", body=ADULT)
            await p.store.add_code("WELCOME10", Fraction(1, 10), now_ms())
            lite_25k = {**LITE_10K, "size_cents": 2_500_000}
            plain = (await p.call("POST", "/me/quote", body=lite_25k)).json()
            assert (plain["list_price_cents"], plain["price_cents"]) == (10_900, 10_900)
            assert plain["discount_kind"] == "none"
            coded = await p.call("POST", "/me/quote", body={**lite_25k, "code": "WELCOME10"})
            assert coded.status_code == 200, coded.text
            q = coded.json()
            assert (q["price_cents"], q["discount_cents"]) == (9_810, 1_090)
            assert (q["discount_kind"], q["discount_percent"]) == ("code", "10")
            unknown = await p.call("POST", "/me/quote", body={**lite_25k, "code": "NOPE1"})
            assert unknown.status_code == 422
            assert unknown.json()["detail"]["code"] == "unknown_code"
            capped = await p.call("POST", "/me/quote", body={**LITE_10K, "code": "WELCOME10"})
            assert capped.status_code == 422  # D-13.17: no codes on Lite 10K
            assert (await p.call("GET", "/me")).json()["orders"] == []  # nothing placed
            assert (await p.call("POST", "/me/quote", "u2", body=lite_25k)).status_code == 404

            # a code once per trader (D-15.78), on any product, while the
            # order with it has not failed
            placed = await p.call("POST", "/orders", body={**lite_25k, "code": "WELCOME10"})
            assert placed.status_code == 201, placed.text
            for body in ({**lite_25k, "code": "WELCOME10"}, {**LITE_10K, "code": "WELCOME10"}):
                again = await p.call("POST", "/me/quote", body=body)
                assert (again.status_code, again.json()["detail"]["code"]) == (409, "code_used")
            refused = await p.call("POST", "/orders", body={**lite_25k, "code": "WELCOME10"})
            assert (refused.status_code, refused.json()["detail"]["code"]) == (409, "code_used")
            await p.call("POST", "/me", "u2", body=ADULT)
            other = await p.call("POST", "/me/quote", "u2", body={**lite_25k, "code": "WELCOME10"})
            assert other.status_code == 200  # another trader may still use it

    asyncio.run(scenario())
