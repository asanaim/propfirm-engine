"""Identity checks, contracts, documents, stage reviews and funded onboarding."""

import io
from datetime import date
from typing import Annotated, Any

import segno
from fastapi import FastAPI, HTTPException, Path, Query, Request
from fastapi.responses import Response

from propfirm.api.auth import Principal
from propfirm.api.bodies import (
    CertificateNameBody,
    DecisionBody,
    SandboxKycBody,
    SignBody,
)
from propfirm.api.common import (
    ONB_STATUSES,
    STATUSES,
    Approver,
    D,
    IdentityReviewer,
    OnbId,
    PrgId,
    Trader,
    Viewer,
    _cif,
    _documents_of,
    _lifecycle,
    _onboarding,
)
from propfirm.api.deps import (
    Deps,
    Ident,
)
from propfirm.api.views import (
    _onboarding_refused,
    onboarding_view,
    progression_view,
)
from propfirm.audit.http import client_ip
from propfirm.customers.countries import alpha2
from propfirm.customers.documents import kind_of, printed_name, public_name
from propfirm.customers.four_eyes import open_proposal, proposal_json
from propfirm.customers.funding import Signature
from propfirm.customers.kyc import (
    KycDecision,
    KycError,
    SandboxKyc,
    SeenNotices,
    didit_webhook_valid,
)
from propfirm.customers.lifecycle_store import DecisionError
from propfirm.customers.onboarding_store import OnboardingRecord, OnboardingStateError
from propfirm.customers.preferences import PreferenceError

# --- funded onboarding --------------------------------------------------------


async def verification_url(deps: Deps, record: OnboardingRecord) -> str | None:
    if record.status != "verification" or record.kyc is None:
        return None
    store = _onboarding(deps).store
    case = await store.case(record.kyc)
    if case is None or await store.result(record.kyc) is not None:
        return None
    return case.url


def _site_base(deps: Deps, request: Request) -> str:
    """The portal's address: the configured one, else the address the
    request came to (the portal's web server keeps the Host header)."""
    if deps.public_url:
        return deps.public_url.rstrip("/")
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("host", "localhost")
    return f"{proto}://{host}"


async def decide(deps: Deps, me: Principal, prg: str, approve: bool, reason: str) -> Any:
    try:
        record = await _lifecycle(deps).decide(
            prg, approve, me.subject, me.email, reason, deps.clock()
        )
    except DecisionError as exc:
        status = {
            "unknown": 404,
            "not_in_review": 409,
            "own_progression": 403,
            "four_eyes": 403,
            "open_case": 409,
        }[exc.code]
        raise HTTPException(
            status_code=status, detail={"code": exc.code, "message": str(exc)}
        ) from exc
    waiting = open_proposal(await _lifecycle(deps).store.history(prg))
    return {**progression_view(record), "proposal": proposal_json(waiting)}


async def decide_onboarding(
    deps: Deps, me: Principal, onb: str, approve: bool, reason: str
) -> dict[str, Any]:
    try:
        record = await _onboarding(deps).decide(
            onb, approve, me.subject, me.email, reason, deps.clock()
        )
    except OnboardingStateError as exc:
        raise _onboarding_refused(exc) from exc
    waiting = open_proposal(await _onboarding(deps).store.history(onb))
    return {**onboarding_view(record), "proposal": proposal_json(waiting)}


async def _certificate_name(deps: Deps, cif: str) -> tuple[str, str | None]:
    """The trader's choice of name for certificates (D-15.86); the full name
    where preferences are not configured."""
    if deps.preferences is None:
        return "full", None
    found: tuple[str, str | None] = await deps.preferences.certificate_name(cif)
    return found


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""

    @app.post("/me/onboardings/{onb}/verification")
    async def start_verification(deps: D, me: Trader, onb: OnbId) -> dict[str, Any]:
        """Open (or return) the identity check; answers where to complete it."""
        cif = await _cif(deps, me)
        try:
            record = await _onboarding(deps).start_verification(onb, cif, deps.clock())
        except OnboardingStateError as exc:
            raise _onboarding_refused(exc) from exc
        except KycError as exc:
            raise HTTPException(status_code=502, detail="identity provider unavailable") from exc
        return {**onboarding_view(record), "verification_url": await verification_url(deps, record)}

    @app.get("/me/documents")
    async def my_documents(deps: D, me: Trader) -> dict[str, Any]:
        """The trader's documents (D-15.26): certificates of each stage
        passed, each funded account opened and each payout paid, with the
        code anyone can check them by; signed agreements; invoices."""
        cif = await _cif(deps, me)
        style, nickname = await _certificate_name(deps, cif.cif)
        return {
            # the name printed on the trader's certificates (D-15.86)
            "holder": printed_name(cif.full_name, style, nickname),
            "name": {"style": style, "nickname": nickname},
            "sealed": deps.seal is not None,
            "documents": await _documents_of(deps, cif),
        }

    @app.put("/me/certificate-name")
    async def set_certificate_name(
        deps: D, me: Trader, body: CertificateNameBody
    ) -> dict[str, Any]:
        """Choose the name on my certificates (D-15.86): my full name, my
        first name and initial, or a nickname. A public check shows the
        nickname, or else the first name and initial, never the full name."""
        cif = await _cif(deps, me)
        if deps.preferences is None:
            raise HTTPException(status_code=503, detail="preferences are not configured")
        try:
            style, nickname = await deps.preferences.choose_certificate_name(
                cif.cif, body.style, body.nickname, deps.clock()
            )
        except PreferenceError as exc:
            raise HTTPException(422, {"code": exc.code, "message": str(exc)}) from exc
        return {
            "holder": printed_name(cif.full_name, style, nickname),
            "name": {"style": style, "nickname": nickname},
        }

    @app.get("/verify/{code}/qr.svg")
    async def verify_qr(
        deps: D, request: Request, code: Annotated[str, Path(max_length=40)]
    ) -> Response:
        """A QR code of the certificate's check page (public), for the
        printed certificate. Made only for a genuine code."""
        if deps.seal is None or (ref := deps.seal.ref_of(code)) is None:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "no code"})
        url = f"{_site_base(deps, request)}/verify/{deps.seal.code(ref)}"
        out = io.BytesIO()
        segno.make(url, error="m").save(
            out, kind="svg", scale=4, border=2, xmldecl=False, dark="#0f2b33", light="#ffffff"
        )
        return Response(
            out.getvalue(),
            media_type="image/svg+xml",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.get("/verify/{code}")
    async def verify(deps: D, code: Annotated[str, Path(max_length=40)]) -> dict[str, Any]:
        """Check a certificate by its code (public, D-15.26): what it
        certifies, to whom (first name and initial) and when, as the records
        stand now. A code that is not genuine, or whose record no longer
        qualifies (a payout reversed, a pass denied), is not found."""
        missing = HTTPException(
            status_code=404,
            detail={"code": "not_found", "message": "no certificate has this code"},
        )
        if deps.seal is None:
            raise HTTPException(status_code=503, detail="certificates cannot be checked here")
        ref = deps.seal.ref_of(code)
        if ref is None:
            raise missing
        kind = kind_of(ref)
        owner: str | None = None
        found: dict[str, Any] = {}
        if kind == "pass" and deps.lifecycle is not None:
            p = await deps.lifecycle.store.progression(ref)
            if p is not None and p.status != "denied":
                owner = p.cif
                found = {"product_id": p.product_id, "size_cents": p.size_cents,
                         "stage": p.from_stage, "at": p.passed_at}  # fmt: skip
        elif kind == "funded" and deps.onboarding is not None:
            o = await deps.onboarding.store.onboarding(ref)
            if o is not None and o.status == "provisioned":
                events = {e.kind: e.ts for e in await deps.onboarding.store.history(ref)}
                owner = o.cif
                opened = events.get("provisioned", o.created_at)
                found = {"product_id": o.product_id, "size_cents": o.size_cents,
                         "stage": "funded", "at": opened}  # fmt: skip
        elif kind == "payout" and deps.payouts is not None:
            po = await deps.payouts.store.payout(ref)
            if po is not None and po.status == "paid" and po.paid_at is not None:
                owner = po.cif
                found = {"amount_cents": po.trader_amount_cents, "at": po.paid_at}
        holder = None if owner is None else await deps.customers.cif(owner)
        if holder is None:
            raise missing
        style, nickname = await _certificate_name(deps, holder.cif)
        return {"code": f"{ref}-{code.strip().upper().split('-')[-1]}", "kind": kind,
                "holder": public_name(holder.full_name, style, nickname), "product_id": None,
                "size_cents": None, "stage": None, "amount_cents": None} | found  # fmt: skip

    @app.get("/me/onboardings/{onb}")
    async def my_onboarding(deps: D, me: Trader, onb: OnbId) -> dict[str, Any]:
        """One of my funded onboardings, with the identity check's address while it waits for me.
        404 when not mine.
        """
        cif = await _cif(deps, me)
        record = await _onboarding(deps).store.onboarding(onb)
        if record is None or record.cif != cif.cif:
            raise HTTPException(status_code=404, detail="unknown onboarding")
        return {**onboarding_view(record), "verification_url": await verification_url(deps, record)}

    @app.get("/me/onboardings/{onb}/contract")
    async def contract(deps: D, me: Trader, onb: OnbId) -> dict[str, Any]:
        """The agreement to read before signing (and after)."""
        cif = await _cif(deps, me)
        store = _onboarding(deps).store
        record = await store.onboarding(onb)
        if record is None or record.cif != cif.cif or record.contract is None:
            raise HTTPException(status_code=404, detail="no contract")
        found = await store.contract(record.contract)
        assert found is not None
        return {
            "contract": found.contract,
            "template": found.template,
            "sha256": found.sha256,
            "draft": found.draft,
            "body": found.body,
            "created_at": found.created_at,
        }

    @app.post("/me/onboardings/{onb}/sign")
    async def sign(
        deps: D, me: Trader, onb: OnbId, body: SignBody, request: Request
    ) -> dict[str, Any]:
        """Sign as the verified person: type the name on the identity document
        and confirm the SHA-256 of the text read."""
        cif = await _cif(deps, me)
        signature = Signature(
            subject=me.subject,
            typed_name=body.full_name,
            sha256=body.sha256,
            # L16 (D-15.138): the signer's address, as the trusted proxy reported it
            ip=client_ip(
                request.headers.get(deps.client_ip_header) if deps.client_ip_header else None,
                request.client.host if request.client else None,
            )
            or None,
            user_agent=request.headers.get("user-agent"),
        )
        try:
            record = await _onboarding(deps).sign(onb, cif, signature, deps.clock())
        except OnboardingStateError as exc:
            raise _onboarding_refused(exc) from exc
        return onboarding_view(record)

    seen = SeenNotices()

    @app.post("/webhooks/didit")
    async def didit_webhook(deps: D, request: Request) -> dict[str, Any]:
        """Didit's notice that a session changed: checked, then the outcome is
        read from Didit itself."""
        secret = deps.didit_webhook_secret
        onboarding = deps.onboarding
        if not secret or onboarding is None or onboarding.kyc.name != "didit":
            raise HTTPException(status_code=404, detail="not found")
        body = await request.body()
        valid = didit_webhook_valid(
            body,
            request.headers.get("x-signature-v2"),
            request.headers.get("x-timestamp"),
            secret,
            deps.clock() // 1000,
        )
        if not valid:
            raise HTTPException(status_code=401, detail="invalid signature")
        session_id = (await request.json()).get("session_id")
        if not isinstance(session_id, str):
            return {"ok": True}
        signature = request.headers.get("x-signature-v2") or ""
        if not seen.claim(signature, deps.clock() // 1000):
            return {"ok": True}  # the same notice again: already acted on
        try:
            await onboarding.kyc_update("didit", session_id, deps.clock())
        except KycError as exc:  # Didit retries; the poll catches up too
            seen.release(signature)
            raise HTTPException(status_code=503, detail="decision not readable yet") from exc
        except BaseException:
            seen.release(signature)
            raise
        return {"ok": True}

    @app.post("/dev/kyc/{session_id}/complete")
    async def sandbox_kyc(
        deps: D, me: Trader, session_id: Ident, body: SandboxKycBody
    ) -> dict[str, Any]:
        """Sandbox only: pretend the customer finished the identity check."""
        onboarding = deps.onboarding
        if not deps.sandbox or onboarding is None or not isinstance(onboarding.kyc, SandboxKyc):
            raise HTTPException(status_code=404, detail="not found")
        cif = await _cif(deps, me)
        case = await onboarding.store.case_by_session("sandbox", session_id)
        if case is None or case.cif != cif.cif:
            raise HTTPException(status_code=404, detail="unknown session")
        if body.result == "declined":
            decision = KycDecision("declined", detail={"status": "Declined"})
        else:
            decision = KycDecision(
                "approved",
                full_name=body.full_name or cif.full_name,
                date_of_birth=date.fromisoformat(body.date_of_birth)
                if body.date_of_birth
                else cif.date_of_birth,
                document_country=alpha2(body.document_country) or cif.residence_country,
                detail={"status": "Approved"},
            )
        onboarding.kyc.complete(session_id, decision)
        await onboarding.kyc_update("sandbox", session_id, deps.clock())
        record = await onboarding.store.waiting_on(case.kyc)
        return {"kyc": case.kyc, "result": body.result, "still_waiting": record}

    # --- employees: stage progression ------------------------------------------------

    @app.get("/staff/progressions")
    async def progressions(
        deps: D,
        me: Viewer,
        status: STATUSES = "review",
        limit: Annotated[int, Query(ge=1, le=1_000)] = 200,
    ) -> list[dict[str, Any]]:
        """Progressions in one status; by default the funded reviews waiting."""
        found = await _lifecycle(deps).store.with_status(status, limit)
        return [progression_view(p) for p in found]

    @app.get("/staff/progressions/{prg}")
    async def progression(deps: D, me: Viewer, prg: PrgId) -> dict[str, Any]:
        """One progression with its full history."""
        store = _lifecycle(deps).store
        record = await store.progression(prg)
        if record is None:
            raise HTTPException(status_code=404, detail="unknown progression")
        history = [
            {"kind": e.kind, "ts": e.ts, "detail": dict(e.detail)} for e in await store.history(prg)
        ]
        waiting = proposal_json(open_proposal(await store.history(prg)))
        return {**progression_view(record), "proposal": waiting, "history": history}

    @app.post("/staff/progressions/{prg}/approve")
    async def approve(deps: D, me: Approver, prg: PrgId, body: DecisionBody) -> dict[str, Any]:
        """Approve a funded review: funded onboarding follows (step 3b). Rule
        AC00: the first decision is a proposal; a second person, never the
        proposer, carries it out (the same decision) or rejects it."""
        result: dict[str, Any] = await decide(deps, me, prg, True, body.reason)
        return result

    @app.post("/staff/progressions/{prg}/deny")
    async def deny(deps: D, me: Approver, prg: PrgId, body: DecisionBody) -> dict[str, Any]:
        """Deny a stage pass awaiting approval, with a reason; no next stage is opened."""
        result: dict[str, Any] = await decide(deps, me, prg, False, body.reason)
        return result

    # --- employees: identity reviews ---------------------------------------------------

    @app.get("/staff/onboardings")
    async def onboardings(
        deps: D,
        me: Viewer,
        status: ONB_STATUSES = "review",
        limit: Annotated[int, Query(ge=1, le=1_000)] = 200,
    ) -> list[dict[str, Any]]:
        """Onboardings in one status; by default the identity reviews waiting."""
        found = await _onboarding(deps).store.with_status(status, limit)
        return [onboarding_view(o) for o in found]

    @app.get("/staff/onboardings/{onb}")
    async def onboarding(deps: D, me: Viewer, onb: OnbId) -> dict[str, Any]:
        """One onboarding with its full history and the verified identity."""
        store = _onboarding(deps).store
        record = await store.onboarding(onb)
        if record is None:
            raise HTTPException(status_code=404, detail="unknown onboarding")
        history = [
            {"kind": e.kind, "ts": e.ts, "detail": dict(e.detail)} for e in await store.history(onb)
        ]
        verified = None
        if record.kyc is not None:
            result = await store.result(record.kyc)
            if result is not None:
                verified = {
                    "kyc": result.kyc,
                    "result": result.result,
                    "full_name": result.full_name,
                    "date_of_birth": result.date_of_birth.isoformat()
                    if result.date_of_birth
                    else None,
                    "document_country": result.document_country,
                }
        waiting = proposal_json(open_proposal(await store.history(onb)))
        # a contract not issued for want of the firm name and governing law
        # (gap G2, D-15.153): said on the record, not only in the log
        terms_missing = record.status == "contract" and not await _onboarding(deps).contract_ready()
        return {
            **onboarding_view(record),
            "waiting_for": "contract_terms" if terms_missing else None,
            "verified": verified,
            "proposal": waiting,
            "history": history,
        }

    @app.post("/staff/onboardings/{onb}/approve")
    async def approve_onboarding(
        deps: D, me: IdentityReviewer, onb: OnbId, body: DecisionBody
    ) -> dict[str, Any]:
        """Accept a verified identity that differs from the customer record.
        Rule AC00: two people, as a funded review."""
        return await decide_onboarding(deps, me, onb, True, body.reason)

    @app.post("/staff/onboardings/{onb}/deny")
    async def deny_onboarding(
        deps: D, me: IdentityReviewer, onb: OnbId, body: DecisionBody
    ) -> dict[str, Any]:
        """Deny a funded onboarding after the identity review, with a reason; no funded account is
        opened.
        """
        return await decide_onboarding(deps, me, onb, False, body.reason)
