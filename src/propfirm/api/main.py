"""The API process, wired to PostgreSQL, Valkey and Keycloak from the
environment.

    uvicorn propfirm.api.main:app --host 127.0.0.1 --port 8000

Needs OIDC_ISSUER and OIDC_JWKS_URL (the Keycloak realm). Checkout runs
only with PROPFIRM_SANDBOX=1 until the real payment and screening
providers are connected (C6, C7); without it, checkout answers 503.
A background task retries paid orders whose account is not open yet, and
admin stage-limit changes the engine has not journaled yet; another, every
second, turns new stage passes into progressions, opens the next
evaluation accounts, and moves funded onboardings on (starting them for
approved funded reviews, reading identity-check outcomes no webhook
brought, issuing contracts and opening signed funded accounts), carries out
confirmed case decisions, and moves payouts on (once approved: checked
again, debited by the engine, sent, confirmed).

Payouts run only with PROPFIRM_SANDBOX=1 (the sandbox payout provider sends
nothing) until the NOWPayments payout client is connected (C6); without it,
the payout endpoints answer 503. Security emails (a payout wallet added or
changed) go out through SMTP when SMTP_HOST and MAIL_FROM are set (with
SMTP_PORT, SMTP_TLS, SMTP_USERNAME, SMTP_PASSWORD), otherwise through the
sandbox mailer, which sends nothing; payouts never run without one of them.

Funded onboarding runs with the sandbox identity check under
PROPFIRM_SANDBOX=1, or with Didit when DIDIT_API_KEY, DIDIT_WORKFLOW_ID and
DIDIT_WEBHOOK_SECRET are set (and PROPFIRM_PUBLIC_URL for the callback);
otherwise its endpoints answer 503. At start the cached order, customer and progression
statuses are rebuilt from their histories; a correction (the cache was
edited by hand) is logged as a warning.
"""

import asyncio
import logging
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import asyncpg
import httpx
import valkey.asyncio as avalkey
from fastapi import FastAPI

from propfirm.api.app import Deps, create_app
from propfirm.api.auth import AppClients, JwksKeys, TokenVerifier
from propfirm.api.edge_limit import EdgeLimit
from propfirm.api.stream_slots import StreamSlots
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
from propfirm.customers.corrections import Corrections
from propfirm.customers.detectors import Detectors
from propfirm.customers.directory import Reports, TraderDirectory
from propfirm.customers.disputes import Disputes
from propfirm.customers.documents import Seal
from propfirm.customers.erasure import Erasures
from propfirm.customers.exposure import Exposure
from propfirm.customers.funding import Onboarding
from propfirm.customers.inbox import Inbox
from propfirm.customers.incidents import Incidents
from propfirm.customers.kyc import DiditKyc, KycProvider, SandboxKyc, WorkflowScreening
from propfirm.customers.liability import Liabilities
from propfirm.customers.lifecycle import Lifecycle
from propfirm.customers.lifecycle_store import ProgressionStore
from propfirm.customers.loss_pushes import LossPushes, LossPushStore
from propfirm.customers.marketing import Marketing
from propfirm.customers.newsletter import Newsletter, SiteContact
from propfirm.customers.notifications import (
    Mailer,
    Notifications,
    NotificationStore,
    SandboxMailer,
    SmtpMailer,
)
from propfirm.customers.onboarding_store import OnboardingStore
from propfirm.customers.partner_identity import PartnerIdentity
from propfirm.customers.partners import Partners
from propfirm.customers.payout_service import Payouts
from propfirm.customers.payout_store import PayoutStore
from propfirm.customers.preferences import Preferences
from propfirm.customers.proof import Proof
from propfirm.customers.providers import (
    SandboxPayments,
    SandboxPayouts,
    SandboxScreener,
    Screener,
)
from propfirm.customers.push import HttpPushSender, Pushes, PushStore, SettingsKeys
from propfirm.customers.rails import NoDefaultRail, Rails, SandboxRail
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
from propfirm.customers.store import CustomerStore
from propfirm.customers.subscribers import Subscribers
from propfirm.customers.support import Support
from propfirm.customers.transfers import NoPayoutRail, Transfers, WithdrawalRails
from propfirm.customers.transparency import Transparency
from propfirm.customers.trials import Trials
from propfirm.customers.unpaid import UnpaidReminders
from propfirm.customers.webpush import SandboxPushSender, subject_from
from propfirm.journal.stream import InputStreamWriter
from propfirm.newsfeed.alerts import SourceAlerts, SourceStore
from propfirm.newsfeed.collector import Collector, collect_forever
from propfirm.policy import load_policy
from propfirm.rules.calendar import load_calendars
from propfirm.service.config import ConfigError, ServiceConfig
from propfirm.service.feeder import now_ms
from propfirm.service.gateway import Gateway
from propfirm.service.live import LiveReader
from propfirm.service.metrics import API_METRICS
from propfirm.service.metrics import start as start_metrics
from propfirm.service.projector import HistoryReader, ensure_read_model
from propfirm.service.reference import ReferenceReader
from propfirm.service.router import FeedEventStore, FeedReader
from propfirm.settings.images import SiteImages
from propfirm.settings.methods import Vault
from propfirm.settings.newsdesk import Author, NewsDesk, NewsStore
from propfirm.settings.service import Settings
from propfirm.settings.store import SettingsStore
from propfirm.staff.cutoff import Cutoffs, IdentityProvider, KeycloakAdmin, SandboxIdentity
from propfirm.staff.desk import ApprenticeDesk, StaffDesk, load_duties
from propfirm.staff.directory import Actor, Directory, Owner
from propfirm.staff.oversight import Oversight, oversight_policy
from propfirm.staff.push import StaffPushes, StaffPushStore
from propfirm.staff.store import StaffStore

RECONCILE_S = 10.0
CUTOFF_S = 60.0
LIFECYCLE_S = 1.0
log = logging.getLogger(__name__)


async def _reconcile_forever(
    checkout: Checkout | None, settings: Settings, disputes: Disputes
) -> None:
    while True:
        await asyncio.sleep(RECONCILE_S)
        API_METRICS.round_started("reconcile", now_ms())
        try:
            await settings.publish_pending(now_ms())
        except Exception:  # retried next round; the previous limits stay in force
            log.exception("setting publication retry failed")
        try:  # a refund's or chargeback's effects left pending (audit M2)
            await disputes.finish_pending(now_ms())
        except Exception:  # retried next round; the record stands
            log.exception("dispute effects retry failed")
        if checkout is None:
            continue
        try:
            await checkout.reconcile(now_ms())
        except Exception:  # retried next round; the order stays paid
            log.exception("provisioning retry failed")


async def _oversight_forever(oversight: Oversight, settings: Settings) -> None:
    """Escalations and dormant accounts, every minute."""
    while True:
        API_METRICS.round_started("oversight", now_ms())
        try:
            staff = (await settings.current()).staff
            await oversight.advance(now_ms(), oversight_policy(staff))
        except Exception:  # retried next round
            log.exception("oversight round failed")
        await asyncio.sleep(CUTOFF_S)


async def _cutoffs_forever(cutoffs: Cutoffs) -> None:
    """Leavers' logins disabled at the identity provider, every minute."""
    while True:
        API_METRICS.round_started("cutoffs", now_ms())
        try:
            await cutoffs.advance(now_ms())
        except Exception:  # retried next round; late ones are alerted
            log.exception("leaver cut-off round failed")
        await asyncio.sleep(CUTOFF_S)


SYSTEM_CALENDAR = "system:calendar"


async def _publish_calendars(
    news: NewsDesk, live: LiveReader, clock: Callable[[], int] = now_ms
) -> None:
    """Publish the calendar files at start-up; events the engine already
    shows are skipped, and any other repeat is refused by the engine."""
    try:
        known = frozenset(e["event_id"] for e in await live.news())
        versions = ", ".join(c.version for c in news.calendars) or "none"
        who = Author(SYSTEM_CALENDAR, None, f"automatic at start-up ({versions})")
        done = await news.publish_all(who, clock(), known)
        log.info("news calendar: %d events sent at start-up", len(done))
    except Exception:
        log.exception("news calendar publication at start-up failed")


async def _lifecycle_forever(
    lifecycle: Lifecycle,
    onboarding: Onboarding | None,
    cases: Casework,
    payouts: Payouts | None,
    notifications: Notifications | None,
    scaling: Scaling | None = None,
    trials: Trials | None = None,
    referrals: Referrals | None = None,
    books: Books | None = None,
    reserve: Reserve | None = None,
    clusters: Clusters | None = None,
    classes: Classes | None = None,
    detectors: Detectors | None = None,
    exposure: Exposure | None = None,
    cohorts: Cohorts | None = None,
    risk: RiskSync | None = None,
    stale: StalePrice | None = None,
    newsletter: Newsletter | None = None,
    statements: Statements | None = None,
    pushes: Pushes | None = None,
    staff_pushes: StaffPushes | None = None,
    loss_pushes: LossPushes | None = None,
    commission: Commission | None = None,
) -> None:
    while True:
        await asyncio.sleep(LIFECYCLE_S)
        API_METRICS.round_started("lifecycle", now_ms())
        try:
            await lifecycle.poll(now_ms())
            await lifecycle.advance(now_ms())
        except Exception:  # retried next round; passes wait in the journal
            log.exception("stage progression round failed")
        try:
            await cases.news_violations(now_ms())  # restricted-window fills: integrity alerts
        except Exception:  # retried next round; the cursor moves only with the alerts
            log.exception("raising news-violation alerts failed")
        try:
            await cases.advance(now_ms())  # confirmed decisions not yet carried out
        except Exception:  # retried next round
            log.exception("carrying out case decisions failed")
        if payouts is not None:
            try:
                await payouts.advance(now_ms())  # each payout's next step, recorded first
            except Exception:  # retried next round
                log.exception("payout round failed")
        if clusters is not None:
            try:  # links customers as one person, at most hourly (D-14.27)
                await clusters.link(now_ms())
            except Exception:
                log.exception("cluster linking failed")
        if detectors is not None:
            try:  # behaviour detectors, at most hourly (D-14.29)
                await detectors.run(now_ms())
            except Exception:
                log.exception("detectors failed")
        if exposure is not None:
            try:  # the exposure desk, every few minutes (D-14.32)
                await exposure.watch(now_ms())
            except Exception:
                log.exception("exposure watch failed")
        if cohorts is not None:
            try:  # the cohort alarm, every few hours (D-14.33)
                await cohorts.watch(now_ms())
            except Exception:
                log.exception("cohort watch failed")
        if risk is not None:
            try:  # automatic risk limits to the engine, when they change (D-14.34)
                await risk.sync(now_ms())
            except Exception:
                log.exception("risk limit sync failed")
        if stale is not None:
            try:  # fills against the reference source, every minute (D-14.36)
                await stale.check(now_ms())
            except Exception:
                log.exception("stale price check failed")
        if newsletter is not None:
            try:  # newsletter emails, a batch a minute (D-15.2)
                await newsletter.send_due(now_ms())
            except Exception:
                log.exception("newsletter sending failed")
        if statements is not None:
            try:  # the weekly account statements, from Saturday 06:00 UTC (D-15.10)
                await statements.run(now_ms())
            except Exception:
                log.exception("weekly statements failed")
        if classes is not None:
            try:  # classes every funded account, once a day (D-14.28)
                await classes.run(now_ms())
            except Exception:
                log.exception("trader classes failed")
        frozen = False
        if reserve is not None:
            try:  # records each change of the coverage state, at most a minute apart
                await reserve.watch(now_ms())
                frozen = limits(await reserve.state()).scaling_frozen
            except Exception:
                log.exception("reserve watch failed")
        if scaling is not None and not frozen:  # D-14.23: frozen while cover is thin
            try:  # proposes due scaling steps, at most hourly (D-14.8)
                await scaling.run(now_ms())
            except Exception:
                log.exception("scaling check failed")
        if trials is not None:
            try:  # ends free trials past their days, at most hourly (D-13.17)
                await trials.expire_due(now_ms())
            except Exception:
                log.exception("trial expiry failed")
        if referrals is not None:
            try:  # commission on referred customers' first paid accounts (D-14.15)
                await referrals.accrue(now_ms())
            except Exception:
                log.exception("referral accrual failed")
        if commission is not None:
            try:  # partners' approved commission cash outs, sent and confirmed (D-15.59)
                await commission.advance(now_ms())
            except Exception:
                log.exception("commission cash out round failed")
        if books is not None:
            try:  # the operator ledger from the source records (D-14.16)
                await books.sync(now_ms())
            except Exception:
                log.exception("operator ledger sync failed")
        if notifications is not None:
            try:
                await notifications.advance(now_ms())  # security emails not sent yet
            except Exception:  # retried next round
                log.exception("sending notices failed")
        if loss_pushes is not None:
            try:  # early warnings before a breach, as push notices (D-15.50)
                await loss_pushes.watch(now_ms())
            except Exception:  # looked at again next round
                log.exception("early warning pushes failed")
        if pushes is not None:
            try:  # the same notices to the browsers turned on (AC12, D-15.42)
                await pushes.advance(now_ms())
            except Exception:  # retried next round
                log.exception("pushing notices failed")
        if staff_pushes is not None:
            try:  # the Office's notifications to staff browsers (AC12, D-15.43)
                await staff_pushes.advance(now_ms())
            except Exception:  # retried next round
                log.exception("pushing staff notifications failed")
        if onboarding is None:
            continue
        try:
            await onboarding.advance(now_ms())
        except Exception:  # retried next round; every step is recorded before it moves on
            log.exception("funded onboarding round failed")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    config = ServiceConfig.from_env(os.environ)
    start_metrics("api")
    if not config.oidc_issuer or not config.oidc_jwks_url:
        raise ConfigError("OIDC_ISSUER and OIDC_JWKS_URL are required")
    client = avalkey.Valkey.from_url(config.valkey_url)
    pool = await asyncpg.create_pool(config.database_url, min_size=1, max_size=10)
    http = httpx.AsyncClient()
    tasks: list[asyncio.Task[None]] = []
    try:
        policy = load_policy(config.policy_path)
        gateway = Gateway(InputStreamWriter(client, config.stream), pool, config.schema)
        customers = await CustomerStore.open(pool, config.customer_schema)
        directory = TraderDirectory(pool, config.customer_schema)
        progressions = ProgressionStore(pool, config.customer_schema, config.schema)
        onboardings = OnboardingStore(pool, config.customer_schema)
        case_store = CaseStore(pool, config.customer_schema, config.schema)
        payout_store = PayoutStore(pool, config.customer_schema)
        fixed = (
            await customers.rebuild_status()
            + await progressions.rebuild_status()
            + await onboardings.rebuild_status()
            + await case_store.rebuild_status()
            + await payout_store.rebuild_status()
        )
        if fixed:
            log.warning("cached status differed from the history and was rebuilt: %s", fixed)
        async with pool.acquire() as conn:
            await migrate_audit(conn, config.audit_schema)
            # the read model the rounds below query, before the projector has run
            await ensure_read_model(conn, config.read_schema)
            # certificates' check codes (D-15.26): the given key, else the one kept
            seal = Seal.from_env(os.environ) or await Seal.kept(
                conn, config.customer_schema, now_ms()
            )
        settings_store = await SettingsStore.open(pool, config.settings_schema)
        settings = Settings(
            policy, settings_store, gateway, proposals=settings_store, acceptances=settings_store
        )
        copied = await customers.backfill_terms(await settings.current(), now_ms())
        if copied:
            log.info("%d orders took the terms in force as their own (rule AC03)", copied)
        # the serious events' emails use the templates in force (D-14.1, AC12)
        customers.use_notices(settings)
        payout_store.use_notices(settings)
        news = NewsDesk(
            load_calendars(config.news_dir), NewsStore(pool, config.settings_schema), gateway
        )
        cases = Casework(case_store, customers, settings, gateway)
        staff = Directory(
            await StaffStore.open(pool, config.staff_schema),
            settings,
            [Owner(subject, name) for subject, name in config.staff_owners],
            legacy_roles=config.staff_legacy_roles,
        )
        if added := await staff.bootstrap(now_ms()):
            log.warning("owners recorded in the staff directory: %s", added)
        if not config.staff_owners:
            log.warning("STAFF_OWNERS is empty: no owner in the staff directory")
        desk = StaffDesk(pool, config.staff_schema, load_duties())
        provider: IdentityProvider | None = None
        if config.staff_idp_url:
            provider = KeycloakAdmin(
                http,
                config.staff_idp_url,
                config.staff_idp_realm,
                config.staff_idp_client_id,
                config.staff_idp_client_secret,
            )
        elif config.sandbox:
            provider = SandboxIdentity()
        else:
            log.warning("STAFF_IDP_URL not set: leavers' logins are disabled by hand (alerts)")
        staff_policy = policy.staff
        cutoffs = Cutoffs(
            staff.store,
            provider,
            desk,
            staff_policy.leaver_cutoff_alert_minutes,
            staff_policy.leaver_cutoff_max_hours,
        )
        tasks.append(asyncio.create_task(_cutoffs_forever(cutoffs)))
        oversight = Oversight(pool, config.staff_schema, config.customer_schema, staff.store, desk)
        tasks.append(asyncio.create_task(_oversight_forever(oversight, settings)))
        live = LiveReader(client, config.live_prefix)
        kyc: KycProvider | None = None
        screener: Screener | None = None
        if config.didit:
            assert config.didit_api_key and config.didit_workflow_id
            kyc = DiditKyc(http, config.didit_api_key, config.didit_workflow_id)
            screener = WorkflowScreening()  # the Didit workflow includes AML screening
        elif config.sandbox:
            kyc, screener = SandboxKyc(), SandboxScreener()
        vault = Vault.from_env()
        rails = Rails(  # D-14.24: each payment method's rail, with its secrets
            settings,
            vault,
            http,
            config.public_url,
            sandbox=config.sandbox,
            default=SandboxRail() if config.sandbox else None,
        )
        checkout = None
        if config.sandbox or screener is not None:
            checkout = Checkout(
                customers,
                settings,
                SandboxPayments() if config.sandbox else NoDefaultRail(),
                SandboxScreener() if config.sandbox or screener is None else screener,
                gateway,
                funded=onboardings,
                cases=cases,
                live=live,
            )
        reserve_box: list[Reserve] = []  # built once payouts exist, below

        async def funded_held() -> bool:  # D-14.23: new funded accounts queue in red
            return bool(reserve_box) and limits(await reserve_box[0].state()).funded_queue

        onboarding = None
        if kyc is not None and screener is not None:
            onboarding = Onboarding(
                onboardings,
                customers,
                settings,
                kyc,
                screener,
                gateway,
                checkout,
                sandbox=config.sandbox,
                callback_url=config.public_url,
                cases=cases,
                held=funded_held,
            )
        lifecycle = Lifecycle(progressions, settings, gateway, cases=cases, notices=settings)
        mailer: Mailer | None = None
        if config.smtp_host:
            assert config.mail_from is not None
            mailer = SmtpMailer(
                config.smtp_host,
                config.smtp_port,
                config.mail_from,
                config.smtp_username,
                config.smtp_password,
                config.smtp_tls,
            )
        elif config.sandbox:
            mailer = SandboxMailer()
        notifications = (
            Notifications(NotificationStore(pool, config.customer_schema), mailer)
            if mailer
            else None
        )
        # browser notifications: off until the push key pair is approved and
        # switched on in the Office (AC12, D-15.42); no setting here
        pushes = Pushes(
            PushStore(pool, config.customer_schema),
            SettingsKeys(settings, vault),
            SandboxPushSender() if config.sandbox else HttpPushSender(http),
            subject_from(config.public_url),
        )
        # the same key pair for the Office's notifications to staff (D-15.43)
        staff_pushes = StaffPushes(
            StaffPushStore(pool, config.staff_schema),
            SettingsKeys(settings, vault),
            SandboxPushSender() if config.sandbox else HttpPushSender(http),
            subject_from(config.public_url),
            lambda subject, at: staff.access(Actor(subject), at),
        )
        scaling = Scaling(pool, config.customer_schema, settings, live, gateway)
        trials = Trials(customers, settings, live, gateway)
        referrals = Referrals(pool, config.customer_schema, settings)
        books = Books(pool, config.customer_schema, settings)
        clusters = Clusters(pool, config.customer_schema, config.read_schema, cases)
        detectors = Detectors(
            pool,
            config.customer_schema,
            config.read_schema,
            settings,
            clusters,
            cases,
            [item.event for calendar in news.calendars for item in calendar.events],
            news.releases,  # the collector's and the desk's events too (D-15.155)
        )
        daily_classes = Classes(
            pool, config.customer_schema, config.read_schema, settings, live, customers
        )
        payouts = None
        withdrawals = WithdrawalRails(
            settings, pool, config.customer_schema, sandbox=config.sandbox
        )
        if notifications is not None:
            payouts = Payouts(
                payout_store,
                customers,
                live,
                settings,
                gateway,
                SandboxPayouts() if config.sandbox else NoPayoutRail(),
                identity=onboardings,
                cases=cases,
                notices=settings,
                history=HistoryReader(pool, config.read_schema),
                scaling=scaling,
                withdrawals=withdrawals,
            )
        # D-15.59: partner commission spent on a challenge or cashed out in
        # USDT; cash out stays off by policy until the USDT payouts are set up
        # D-15.148: a partner's own identity check, which counts for cash out
        # only when it is the customer on record
        partner_identity = PartnerIdentity(
            onboardings,
            customers,
            settings,
            kyc if onboarding is not None else None,
            callback_url=config.public_url,
            cases=cases,
        )
        if onboarding is not None:
            onboarding.on_result(partner_identity.result)
        commission = Commission(
            pool,
            config.customer_schema,
            settings,
            customers,
            payout_store,
            SandboxPayouts() if config.sandbox else NoPayoutRail(),
            SandboxScreener() if config.sandbox else screener,
            identity=partner_identity,
        )
        cohorts = Cohorts(
            pool, config.customer_schema, config.read_schema, settings, cases, desk, live
        )
        sign_ins = SignIns(pool, config.customer_schema, settings, customers, cases)
        subscribers = Subscribers(
            pool,
            config.customer_schema,
            settings,
            mailer,
            config.public_url,
        )
        newsletter = Newsletter(
            pool,
            config.customer_schema,
            settings,
            mailer,
            config.public_url,
            SiteContact(settings),
        )
        marketing = Marketing(pool, config.customer_schema, settings, config.public_url)
        reviews = ReviewRequests(pool, config.customer_schema, settings)
        unpaid = UnpaidReminders(pool, config.customer_schema, customers, settings)
        partners = Partners(pool, config.customer_schema)
        claims = Claims(pool, config.customer_schema)
        support = Support(pool, config.customer_schema, settings, live)
        statements = Statements(pool, config.customer_schema, live, settings)
        erasures = Erasures(pool, config.customer_schema, settings, live)
        incidents = Incidents(pool, config.customer_schema)
        stale = StalePrice(
            pool,
            config.customer_schema,
            config.read_schema,
            settings,
            ReferenceReader(client),
            cases,
            customers,
        )
        if payouts is not None:
            payouts.cohorts = cohorts
            payouts.step_ups = sign_ins
        liabilities = (
            None
            if payouts is None
            else Liabilities(pool, config.customer_schema, payouts, live, clusters)
        )
        evaluations = Evaluations(pool, config.customer_schema, live)
        reserve = (
            None
            if liabilities is None
            else Reserve(
                pool, config.customer_schema, settings, books, liabilities, evaluations, desk
            )
        )
        if reserve is not None:
            reserve_box.append(reserve)
        exposure = (
            None
            if payouts is None
            else Exposure(
                pool,
                config.customer_schema,
                settings,
                live,
                HistoryReader(pool, config.read_schema),
                payouts,
                reserve,
                desk,
            )
        )
        disputes = Disputes(
            pool, config.customer_schema, gateway, live, cases, referrals, notices=settings
        )
        tasks.append(asyncio.create_task(_reconcile_forever(checkout, settings, disputes)))
        tasks.append(asyncio.create_task(_publish_calendars(news, live)))
        if config.news_collector:
            agent = config.collector_agent

            async def fetch(url: str) -> str:
                response = await http.get(
                    url, headers={"User-Agent": agent}, timeout=30.0, follow_redirects=True
                )
                response.raise_for_status()
                return response.text

            # source failures are emailed to the news.desk holders in the staff
            # directory, plus NEWS_ALERT_EMAILS, and shown on their staff page
            alerts = SourceAlerts(
                SourceStore(pool, config.settings_schema),
                mailer,
                config.news_alert_emails,
                config.news_alert_remind_hours,
                holders=staff.emails_for,
                notices=desk,
            )
            collector = Collector(news, live, fetch, alerts=alerts)
            tasks.append(
                asyncio.create_task(collect_forever(collector, config.collect_hours * 3600, now_ms))
            )
        tasks.append(
            asyncio.create_task(
                _lifecycle_forever(
                    lifecycle,
                    onboarding,
                    cases,
                    payouts,
                    notifications,
                    scaling,
                    trials,
                    referrals,
                    books,
                    reserve,
                    clusters,
                    daily_classes,
                    detectors,
                    exposure,
                    cohorts,
                    RiskSync(pool, config.customer_schema, settings, exposure, gateway),
                    stale,
                    newsletter,
                    statements,
                    pushes,
                    staff_pushes,
                    LossPushes(LossPushStore(pool, config.customer_schema), settings, live, pushes),
                    commission,
                )
            )
        )
        app.state.deps = Deps(
            live=live,
            history=HistoryReader(pool, config.read_schema),
            gateway=gateway,
            verifier=TokenVerifier(
                config.oidc_issuer, config.oidc_audience, JwksKeys(config.oidc_jwks_url, http)
            ),
            customers=customers,
            app_clients=AppClients(
                frozenset(config.oidc_portal_clients), frozenset(config.oidc_office_clients)
            ),
            leaderboard=customers,
            codes=customers,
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
            exposure=exposure,
            cohorts=cohorts,
            request_rate=RequestRate(
                pool,
                config.customer_schema,
                settings,
                cases,
                SharedCounter(client, config.customer_schema),  # D-15.115
            ),
            receipts=None
            if checkout is None
            else Receipts(pool, config.customer_schema, checkout, rails),
            vault=vault,
            seal=seal,  # D-15.26
            reconciliations=Reconciliations(pool, config.customer_schema),
            disputes=disputes,
            classes=customers,
            scaling=scaling,
            corrections=Corrections(
                pool, config.customer_schema, config.schema, config.read_schema, gateway
            ),
            checkout=checkout,
            policy=settings,
            settings=settings,
            lifecycle=lifecycle,
            onboarding=onboarding,
            cases=cases,
            payouts=payouts,
            traders=directory,
            public_url=config.public_url,
            reports=Reports(pool, config.customer_schema),
            sales_sources=customers,
            system=SystemProbe(
                pool, client, now_ms(), os.environ.get("PIPRIDGE_REVISION", ""), live.head
            ),
            news=news,
            staff=staff,
            desk=desk,
            cutoffs=cutoffs,
            apprentices=ApprenticeDesk(pool, config.staff_schema),
            oversight=oversight,
            source_alerts=SourceAlerts(SourceStore(pool, config.settings_schema), None, ()),
            didit_webhook_secret=config.didit_webhook_secret,
            sandbox=config.sandbox,
            country_header=config.country_header,
            latitude_header=config.latitude_header,
            longitude_header=config.longitude_header,
            sign_ins=sign_ins,
            stale=stale,
            feeds=FeedReader(
                client, config.stream, FeedEventStore(pool, config.settings_schema, None)
            ),
            subscribers=subscribers,
            newsletter=newsletter,
            marketing=marketing,
            reviews=reviews,
            unpaid=unpaid,
            api_tokens=ApiTokens(pool, config.customer_schema),
            partners=partners,
            erasures=erasures,
            incidents=incidents,
            claims=claims,
            proof=Proof(pool, config.customer_schema),
            transparency=Transparency(pool, config.customer_schema),
            support=support,
            statements=statements,
            preferences=Preferences(pool, config.customer_schema),
            inbox=Inbox(pool, config.customer_schema),
            push=pushes,
            staff_push=staff_pushes,
            accounts=customers,
            audit=AuditStore(pool, config.audit_schema),
            client_ip_header=config.client_ip_header,
            edge=EdgeLimit(
                client, config.customer_schema, config.edge_per_min, config.edge_write_per_min
            ),
            streams=StreamSlots(client, config.customer_schema, config.streams_per_login),
            price_source=config.price_source,
            images=SiteImages(pool, config.settings_schema),
        )
        yield
    finally:
        for task in tasks:
            task.cancel()
        await http.aclose()
        await pool.close()
        await client.aclose()


app = create_app(lifespan=lifespan)
