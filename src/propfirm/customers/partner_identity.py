"""A partner's identity check for commission cash out (D-15.145; D-15.59 left
it open).

Cash out needs an approved identity check on record (Tier 2), as trader
payouts do. Until now the only way to one was funded onboarding, so a
partner who never reached a funded account could never cash out. Here a
partner opens the same check with the same provider (Didit) from the
partner area, without an onboarding:

1. `start`: a provider session for the customer (a KYC case, also listed in
   `partner_kyc`); one open at a time, the same link while it is open, and
   at most MAX_KYC_ATTEMPTS sessions that ended without counting, as in
   onboarding. A customer with a check that counts already needs none;
2. the result arrives as for onboarding (the provider's webhook or the
   poll) and is stored once (`kyc_results`);
3. it counts for cash out (`approved_case`) only when the verified person is
   the customer: the same name and date of birth as the customer record,
   of the minimum age on the verified date of birth, and with a document
   country neither gated (when country gating is on) nor refused by the
   partner program. A check that does not match raises an alert, and so
   does one whose identity matches another customer's; an open case holds
   the commission (D-15.113) until staff close it.

A check from funded onboarding counts as before: onboarding ran its own
checks and, for a different name or date of birth, an employee's review.
A partner check approved first is reused by a later funded onboarding,
which runs its checks on it then.

Sanctions screening, the wallet and the two-person decision stay with the
cash out itself (`customers.commission`).
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Protocol

from propfirm.access.gating import age_on, check_country
from propfirm.customers.kyc import KycDecision, KycProvider
from propfirm.customers.onboarding import MAX_KYC_ATTEMPTS, same_name
from propfirm.customers.onboarding_store import KycResult, OnboardingStore
from propfirm.customers.store import CifRecord
from propfirm.policy import Policy, PolicySource

STATUSES = (
    "none",  # never started
    "pending",  # a session is open: finish it at the link
    "declined",  # the provider declined; may try again
    "not_matching",  # approved, but not the customer on record (see `reasons`)
    "attempts_used",  # no attempt left: support decides
    "verified",  # counts for cash out
)


class PartnerIdentityRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class Customers(Protocol):
    async def cif(self, cif: str) -> CifRecord | None: ...


class Alerts(Protocol):
    async def alert(
        self,
        cif: str,
        acc: str | None,
        source: str,
        kind: str,
        severity: str,
        detail: dict[str, Any],
        ts: int,
    ) -> tuple[str, str]: ...


@dataclass(frozen=True, slots=True)
class PartnerIdentityState:
    status: str
    url: str | None = None  # the open session's link (pending)
    attempts_left: int = MAX_KYC_ATTEMPTS
    reasons: tuple[str, ...] = ()  # why an approved check does not count


def refusals(policy: Policy, cif: CifRecord, result: KycResult) -> list[str]:
    """Why an approved partner check does not count for `cif` (empty: it
    counts). Read on the verification's own date, so the answer never
    changes with the day it is asked."""
    found: list[str] = []
    if result.full_name is None or not same_name(cif.full_name, result.full_name):
        found.append("full_name")
    if result.date_of_birth is not None:
        if result.date_of_birth != cif.date_of_birth:
            found.append("date_of_birth")
        age = age_on(result.date_of_birth, _day(result.ts))
        if age < policy.access.min_age:
            found.append(f"age:{age}<{policy.access.min_age}")
    document = result.document_country
    found += check_country(policy.access, document=document).reasons
    if document is not None and document in policy.referrals.refused_countries:
        found.append(f"partner_country:{document}")
    return found


def _day(ts: int) -> date:
    return datetime.fromtimestamp(ts / 1000, UTC).date()


class PartnerIdentity:
    def __init__(
        self,
        store: OnboardingStore,
        customers: Customers,
        policy: PolicySource,
        kyc: KycProvider | None,
        *,
        callback_url: str | None = None,
        cases: Alerts | None = None,
    ) -> None:
        """`kyc`: None when no identity provider is set up; then no partner
        check can be opened, and only onboarding checks count."""
        self._store = store
        self._customers = customers
        self._policy = policy
        self._kyc = kyc
        self._callback = callback_url
        self._cases = cases

    # --- what counts for cash out (customers.commission.Identity) ---------------------

    async def approved_case(self, cif: str) -> KycResult | None:
        """The latest approved check, if it counts for cash out (see the
        module text)."""
        result = await self._store.approved_case(cif)
        if result is None or not await self._store.is_partner_case(result.kyc):
            return result
        customer = await self._customers.cif(cif)
        if customer is None:
            return None
        policy = await self._policy.current()
        return None if refusals(policy, customer, result) else result

    # --- the partner's view -----------------------------------------------------------

    async def state(self, cif: str) -> PartnerIdentityState:
        cases = await self._store.partner_cases(cif)
        used = sum(1 for _, result in cases if result is not None)
        left = max(0, MAX_KYC_ATTEMPTS - used)
        approved = await self._store.approved_case(cif)
        reasons: tuple[str, ...] = ()
        if approved is not None:
            if not await self._store.is_partner_case(approved.kyc):
                return PartnerIdentityState("verified", attempts_left=left)
            customer = await self._customers.cif(cif)
            policy = await self._policy.current()
            reasons = tuple(refusals(policy, customer, approved)) if customer else ("customer",)
            if not reasons:
                return PartnerIdentityState("verified", attempts_left=left)
        if cases and cases[0][1] is None:
            return PartnerIdentityState("pending", cases[0][0].url, left, reasons)
        if reasons:
            status = "not_matching" if left else "attempts_used"
            return PartnerIdentityState(status, attempts_left=left, reasons=reasons)
        if not cases:
            return PartnerIdentityState("none", attempts_left=left)
        return PartnerIdentityState("declined" if left else "attempts_used", attempts_left=left)

    async def start(self, cif: str, ts: int) -> PartnerIdentityState:
        """Open a check (or return the open one's link)."""
        if self._kyc is None:
            raise PartnerIdentityRefused("unavailable", "identity checks are not set up yet")
        policy = await self._policy.current()
        customer = await self._customers.cif(cif)
        if customer is None or customer.status != "registered":
            raise PartnerIdentityRefused("blocked", "this customer cannot continue")
        referrals = policy.referrals
        if not referrals.on or customer.residence_country in referrals.refused_countries:
            raise PartnerIdentityRefused("partner_off", "the partner program is not open to you")
        async with self._store.partner_verifying(cif):
            state = await self.state(cif)
            if state.status in ("verified", "pending"):
                return state
            if state.attempts_left == 0:
                raise PartnerIdentityRefused(
                    "attempts", "no identity check attempts left: please contact support"
                )
            session = await self._kyc.start(f"partner-{cif}", self._callback)
            await self._store.new_partner_case(
                cif, session.provider, session.session_id, session.url, ts
            )
            return await self.state(cif)

    # --- a result arrived (customers.funding.Onboarding.kyc_result) -------------------

    async def result(self, kyc: str, decision: KycDecision, ts: int) -> None:
        """Alerts for an approved partner check: one that is not the customer
        on record, or the same person as another customer."""
        if decision.result != "approved" or self._cases is None:
            return
        if not await self._store.is_partner_case(kyc):
            return
        case = await self._store.case(kyc)
        result = await self._store.result(kyc)
        if case is None or result is None or result.full_name is None:
            return
        customer = await self._customers.cif(case.cif)
        if customer is None:
            return
        policy = await self._policy.current()
        found = refusals(policy, customer, result)
        if found:
            detail = {"partner_kyc": kyc, "reasons": found}
            await self._cases.alert(
                case.cif, None, "partner_identity_mismatch", "fraud", "medium", detail, ts
            )
        if result.date_of_birth is not None:
            others = [
                other
                for other, name in await self._store.verified_elsewhere(
                    case.cif, result.date_of_birth
                )
                if name and same_name(name, result.full_name)
            ]
            if others:  # one person behind two partner records: self-referral?
                same: dict[str, Any] = {"partner_kyc": kyc, "same_identity_as": others}
                await self._cases.alert(
                    case.cif, None, "duplicate_identity", "fraud", "medium", same, ts
                )
