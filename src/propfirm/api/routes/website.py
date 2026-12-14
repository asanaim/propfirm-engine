"""Admin settings for the website: text, images, brand, languages, notices, policies."""

import base64
import os
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Path

from propfirm.api import common  # _engine_conditions through the module: tests replace it
from propfirm.api.bodies import (
    AcceptPolicyBody,
    BrandBody,
    ExtensionBody,
    LanguageBody,
    NoticeTemplateBody,
    NoticeWrapperBody,
    OfferingBody,
    PolicyPageBody,
    SecretBody,
    SiteImageBody,
    SiteModeBody,
    SiteSectionBody,
    TradingNoticeBody,
)
from propfirm.api.common import (
    D,
    ImageFile,
    SettingsChanger,
    SettingsReader,
    Trader,
    _closed,
    _images,
    _images_in_force,
    _mode,
    _policy,
    _settings,
    _site_values,
    _trading_changes,
    _trading_file,
    propose_setting,
)
from propfirm.api.deps import Deps
from propfirm.api.views import (
    _settings_refused,
    page_view,
)
from propfirm.customers import webpush
from propfirm.journal.conditions import conditions_digest
from propfirm.policy import (
    PolicyError,
    all_sizes,
    check_catalogue,
    instant_funding,
    percent_text,
)
from propfirm.seo import (
    FAQ,
    FAQ_HEADING,
)
from propfirm.settings.brand import Brand
from propfirm.settings.extensions import PROVIDERS as EXTENSION_PROVIDERS
from propfirm.settings.extensions import SECRETS as EXTENSION_SECRETS
from propfirm.settings.extensions import Extension, secret_owner
from propfirm.settings.images import KINDS as IMAGE_KINDS
from propfirm.settings.images import ImageRefused, check_upload
from propfirm.settings.languages import DEFAULT as DEFAULT_LANGUAGE
from propfirm.settings.languages import keys as language_keys
from propfirm.settings.languages import language, language_json
from propfirm.settings.methods import SecretsUnavailable
from propfirm.settings.notices import (
    BODY_MAX,
    CHANNELS,
    DEFAULT_WRAPPER,
    EVENTS,
    SUBJECT_MAX,
    WRAPPER_MAX,
    Notices,
    NoticeTemplate,
    NoticeWrapper,
)
from propfirm.settings.offering import Offering
from propfirm.settings.overlay import (
    PAGE_SLUG,
    PolicyPage,
)
from propfirm.settings.service import SettingsError
from propfirm.settings.site import (
    BUILT_IN,
    SECTIONS,
    TYPED_FIGURE,
    SiteMode,
    SiteSection,
    mode_json,
    section_json,
    section_texts,
    with_built_in,
)
from propfirm.settings.trading_notice import TradingNotice


async def _site_words(deps: Deps) -> list[tuple[str, str]]:
    """The approved website words translators may translate, as (where,
    English), each text once (rule AC18); a page section's own words
    while none are approved (D-15.40)."""
    approved = await _settings(deps).site() if deps.settings is not None else {}
    sections = with_built_in(approved)
    seen: dict[str, str] = {}
    for name in sorted(sections):
        for where, text in section_texts(sections[name]):
            seen.setdefault(text, where)
    return [(where, text) for text, where in seen.items()]


async def _known_keys(deps: Deps) -> frozenset[str]:
    return language_keys() | {text for _, text in await _site_words(deps)}


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""

    @app.get("/admin/notices")
    async def admin_notices(deps: D, me: SettingsReader) -> dict[str, Any]:
        """The notification templates (rule AC12): each event's variables and
        built-in wording, the wording in force, and the email wrapper."""
        current = Notices() if deps.settings is None else await deps.settings.notices()
        return {
            "channels": list(CHANNELS),
            "events": {
                name: {
                    "label": e.label,
                    "variables": dict(e.variables),
                    "required": sorted(e.required),
                    "default": {"subject": e.subject, "body": e.body},
                    "sample": dict(e.sample),
                }
                for name, e in EVENTS.items()
            },
            "templates": {
                name: {
                    "subject": current.template(name).subject,
                    "body": current.template(name).body,
                    "approved": name in current.templates,
                }
                for name in EVENTS
            },
            "wrapper": {"email": current.wrapper},
            "default_wrapper": DEFAULT_WRAPPER,
            "limits": {"subject": SUBJECT_MAX, "body": BODY_MAX, "wrapper": WRAPPER_MAX},
        }

    @app.put("/admin/notices/{event}")
    async def propose_notice(
        deps: D,
        me: SettingsChanger,
        event: Annotated[str, Path(pattern=r"^[a-z_]{1,40}$")],
        body: NoticeTemplateBody,
    ) -> dict[str, Any]:
        """New wording for one event's email: a proposal a second admin or
        owner approves (rules AC00, AC12)."""
        try:
            setting = NoticeTemplate(event, body.subject, body.body)
        except PolicyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return await propose_setting(deps, me, setting, body.reason)

    @app.put("/admin/notice-wrapper/{channel}")
    async def propose_wrapper(
        deps: D,
        me: SettingsChanger,
        channel: Annotated[str, Path(pattern=r"^[a-z]{1,20}$")],
        body: NoticeWrapperBody,
    ) -> dict[str, Any]:
        """New text around every email body ({body} once), by proposal."""
        try:
            setting = NoticeWrapper(channel, body.text)
        except PolicyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return await propose_setting(deps, me, setting, body.reason)

    @app.get("/admin/offering")
    async def admin_offering(deps: D, me: SettingsReader) -> dict[str, Any]:
        """Products and account sizes, each on sale or switched off, with the
        allocation cap and the one-Instant rule (review D4)."""
        policy = await _policy(deps)
        c = policy.catalogue
        return {
            "products": [
                {
                    "id": p.id,
                    "name": p.name,
                    "on": p.id not in c.products_off,
                    "instant": instant_funding(p),
                    "sizes": [
                        {"size_cents": s, "price_cents": price, "on": s not in c.sizes_off}
                        for s, price in p.prices_cents
                    ],
                }
                for p in policy.products
            ],
            "sizes": [{"size_cents": s, "on": s not in c.sizes_off} for s in all_sizes(policy)],
            "allocation_cap_cents": policy.scaling.max_allocation_cents,
            "one_instant_funding_per_trader": c.one_instant_funding_per_trader,
            "unpaid_hold_hours": c.unpaid_hold_hours,
            "addons": [
                {
                    "id": o.id,
                    "price_percent": percent_text(o.price),
                    "products": sorted(o.products),
                    "on": o.id not in policy.addons.off,
                }
                for o in policy.addons.offers
            ],
        }

    @app.put("/admin/offering")
    async def propose_offering(deps: D, me: SettingsChanger, body: OfferingBody) -> dict[str, Any]:
        """Switch products or account sizes off (or on again): a proposal a
        second admin or owner approves (rule AC00). Stops new sales only."""
        policy = await _policy(deps)
        addons_off = policy.addons.off if body.addons_off is None else frozenset(body.addons_off)
        setting = Offering(frozenset(body.products_off), frozenset(body.sizes_off), addons_off)
        try:
            check_catalogue(policy, setting.products_off, setting.sizes_off)
            if unknown := sorted(addons_off - {o.id for o in policy.addons.offers}):
                raise PolicyError(f"unknown add-ons {unknown}")
        except PolicyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return await propose_setting(deps, me, setting, body.reason)

    @app.get("/admin/extensions")
    async def admin_extensions(deps: D, me: SettingsReader) -> dict[str, Any]:
        """Each slot: its provider, whether on, its public id and whether its
        secret is set (never the secret; rules AC14, AC22)."""
        found = await _settings(deps).extensions()
        sealed = await _settings(deps).secrets()
        return {
            slot: {
                "provider": provider,
                "enabled": (e := found.get(slot)) is not None and e.enabled,
                "public_id": "" if e is None else e.public_id,
                "secret": None
                if slot not in EXTENSION_SECRETS
                else (secret_owner(slot), EXTENSION_SECRETS[slot]) in sealed,
            }
            for slot, provider in EXTENSION_PROVIDERS.items()
        }

    @app.put("/admin/extensions/{slot}")
    async def propose_extension(
        deps: D,
        me: SettingsChanger,
        slot: Annotated[str, Path(pattern="^(chat|captcha|analytics|push)$")],
        body: ExtensionBody,
    ) -> dict[str, Any]:
        """Switch a slot on or off, or change its public id: a proposal a
        second admin or owner approves (AC00, AC22)."""
        try:
            setting = Extension(slot, body.enabled, body.public_id)
        except PolicyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if body.enabled and slot in EXTENSION_SECRETS:
            sealed = await _settings(deps).secrets()
            if (secret_owner(slot), EXTENSION_SECRETS[slot]) not in sealed:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "secret_first",
                        "message": "approve this slot's secret key first, then switch it on",
                    },
                )
            if slot == "push":
                # the public key must be the approved private key's (D-15.42)
                try:
                    opened = deps.vault.open(sealed[(secret_owner(slot), EXTENSION_SECRETS[slot])])
                except SecretsUnavailable as exc:
                    raise HTTPException(
                        status_code=503, detail={"code": "no_secrets_key", "message": str(exc)}
                    ) from exc
                try:
                    webpush.key_pair(body.public_id, opened)
                except webpush.PushError as exc:
                    raise HTTPException(
                        status_code=422,
                        detail={"code": "key_mismatch", "message": str(exc)},
                    ) from exc
        return await propose_setting(deps, me, setting, body.reason)

    @app.put("/admin/extensions/{slot}/secret")
    async def propose_extension_secret(
        deps: D,
        me: SettingsChanger,
        slot: Annotated[str, Path(pattern="^(captcha|push)$")],
        body: SecretBody,
    ) -> dict[str, Any]:
        """Set or replace a slot's secret: encrypted at once, never shown
        again, in force when an owner approves (AC02, AC14, AC22). The push
        private key must be a P-256 private key (D-15.42)."""
        if slot == "push":
            try:
                webpush.private_scalar(body.value)
            except webpush.PushError as exc:
                raise HTTPException(
                    status_code=422, detail={"code": "bad_key", "message": str(exc)}
                ) from exc
        try:
            sealed = deps.vault.seal(
                secret_owner(slot), EXTENSION_SECRETS[slot], body.value, os.urandom(12)
            )
        except SecretsUnavailable as exc:
            raise HTTPException(
                status_code=503, detail={"code": "no_secrets_key", "message": str(exc)}
            ) from exc
        return await propose_setting(deps, me, sealed, body.reason)

    @app.put("/admin/trading-notice")
    async def propose_trading_notice(
        deps: D, me: SettingsChanger, body: TradingNoticeBody
    ) -> dict[str, Any]:
        """Announce a change of trading conditions: a proposal a second admin
        or owner approves, which publishes it (rules AC00, AC03)."""
        file = _trading_file(deps)
        changes = await _trading_changes(deps, file)
        if changes is None:
            raise _closed(
                "conditions_unknown",
                "the engine has published no trading conditions: start it, then propose",
            )
        if not changes:
            raise _closed(
                "nothing_to_announce",
                "the policy file's trading conditions are those in force: nothing to announce",
            )
        if TYPED_FIGURE.search(body.summary):
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "typed_figure",
                    "message": "the note carries no figures: they are in the computed changes",
                },
            )
        try:
            setting = TradingNotice(
                body.config_version,
                body.effective_at,
                body.summary.strip(),
                conditions_digest(file.instruments),
                changes,
            )
        except PolicyError as exc:
            raise HTTPException(
                status_code=422, detail={"code": "invalid", "message": str(exc)}
            ) from exc
        return await propose_setting(deps, me, setting, body.reason)

    @app.get("/admin/trading-notice")
    async def trading_notice_due(deps: D, me: SettingsReader) -> dict[str, Any]:
        """What a notice would announce now: the policy file's version, the
        version in force and the changes between them (rule AC03)."""
        file = _trading_file(deps)
        changes = await _trading_changes(deps, file)
        found = await _settings(deps).trading_notices()
        return {
            "config_version": file.config_version,
            "in_force": (await common._engine_conditions(deps)).get("config_version"),
            # None: the engine has published no conditions (not running)
            "changes": None if changes is None else list(changes),
            # approved before notices named their conditions: they never take
            # effect and are not shown; a new notice is needed for each
            "unbound": sorted(v for v, n in found.items() if not n.bound),
        }

    @app.get("/admin/languages")
    async def admin_languages(deps: D, me: SettingsReader) -> dict[str, Any]:
        """Every language, on or off, with how much it translates of the
        portal and of the approved website words, and those texts (rule AC18)."""
        found = await _settings(deps).languages()
        known = await _known_keys(deps)
        rows = []
        for code in sorted(found):
            lang = found[code]
            row = language_json(lang)
            row.pop("texts")
            done = sum(1 for key, _ in lang.texts if key in known)
            rows.append(row | {"translated": done, "keys": len(known)})
        site_words = [{"where": where, "text": text} for where, text in await _site_words(deps)]
        return {
            "default": DEFAULT_LANGUAGE,
            "keys": sorted(language_keys()),
            "site_keys": site_words,
            "languages": rows,
        }

    @app.get("/admin/languages/{code}")
    async def admin_language(deps: D, me: SettingsReader, code: str) -> dict[str, Any]:
        """One language as approved, its translations by English text."""
        lang = (await _settings(deps).languages()).get(code)
        if lang is None:
            raise HTTPException(
                status_code=404, detail={"code": "not_found", "message": "no such language"}
            )
        known = await _known_keys(deps)
        return language_json(lang) | {
            "texts": dict(lang.texts),
            "translated": sum(1 for key, _ in lang.texts if key in known),
            "keys": len(known),
        }

    @app.put("/admin/languages/{code}")
    async def propose_language(
        deps: D, me: SettingsChanger, code: str, body: LanguageBody
    ) -> dict[str, Any]:
        """Add or change a language, its translations included: a proposal a
        second admin or owner approves (rules AC00, AC18). Switching one off
        is a change like any other; none is deleted (rule AC27)."""
        try:
            setting = language(
                code, body.name.strip(), body.native.strip(), body.direction,
                body.enabled, body.texts, known=await _known_keys(deps),
            )  # fmt: skip
        except PolicyError as exc:
            raise HTTPException(
                status_code=422, detail={"code": "invalid", "message": str(exc)}
            ) from exc
        return await propose_setting(deps, me, setting, body.reason)

    @app.put("/admin/brand")
    async def propose_brand(deps: D, me: SettingsChanger, body: BrandBody) -> dict[str, Any]:
        """Change the brand: a proposal a second admin or owner approves
        (rules AC00, AC30). Refused when a text would lose its contrast."""
        try:
            setting = Brand(
                body.name.strip(),
                body.ink.lower(),
                body.pip.lower(),
                body.paper.lower(),
                body.font,
                body.logo,
                body.logo_on_dark,
            )
        except PolicyError as exc:
            raise HTTPException(
                status_code=422, detail={"code": "invalid", "message": str(exc)}
            ) from exc
        return await propose_setting(deps, me, setting, body.reason)

    @app.put("/admin/site-mode")
    async def propose_site_mode(deps: D, me: SettingsChanger, body: SiteModeBody) -> dict[str, Any]:
        """Turn maintenance on or off, or open or close registration: a
        proposal a second admin or owner approves (rules AC00, AC16, AC17)."""
        setting = SiteMode(body.maintenance, body.registration_open)
        return await propose_setting(deps, me, setting, body.reason)

    @app.get("/admin/site")
    async def admin_site(deps: D, me: SettingsReader) -> dict[str, Any]:
        """For the editor: each section's fields and items, the approved text
        (with tokens, not filled), each token's value now, and the site's own
        words of a section where the editor starts from them (the questions,
        D-15.38; the About and payouts pages, D-15.40)."""
        sections = await _settings(deps).site()
        return {
            "shapes": {
                name: {
                    "fields": dict(shape.fields),
                    "items": dict(shape.items),
                    "max_items": shape.max_items,
                    "optional": sorted(shape.optional),
                    "images": sorted(shape.images),
                    "figures": sorted(shape.figures),
                    "private": sorted(shape.private),
                    "item_optional": sorted(shape.item_optional),
                }
                for name, shape in SECTIONS.items()
            },
            "sections": {name: section_json(s) for name, s in sorted(sections.items())},
            "tokens": await _site_values(deps),
            "mode": mode_json(await _mode(deps)),
            "defaults": {
                "faq": {
                    "section": "faq",
                    "fields": {"heading": FAQ_HEADING},
                    "items": [{"question": q, "answer": a} for q, a in FAQ],
                }
            }
            | {name: section_json(s) for name, s in sorted(BUILT_IN.items())},
        }

    @app.put("/admin/site/{section}")
    async def propose_site(
        deps: D,
        me: SettingsChanger,
        section: Annotated[str, Path(pattern=r"^[a-z_]{1,20}$")],
        body: SiteSectionBody,
    ) -> dict[str, Any]:
        """New text for one section: a proposal a second admin or owner
        approves (rule AC00). Figures are tokens, never typed (AC08)."""
        try:
            setting = SiteSection(section, body.fields, tuple(body.items))
        except PolicyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if section == "testimonials":
            ids = [int(i["testimonial"]) for i in setting.items]
            gone = ids if deps.claims is None else await deps.claims.missing(ids)
            if gone:
                raise HTTPException(
                    status_code=422,
                    detail=f"testimonials {gone} are unknown or their consent was withdrawn",
                )
        return await propose_setting(deps, me, setting, body.reason)

    @app.get("/admin/site-images")
    async def site_images(deps: D, me: SettingsReader) -> list[dict[str, Any]]:
        """The images uploaded for the website, newest first, each with its
        address and whether an approved setting in force names it (rule
        AC17). Contents are not listed."""
        in_use = await _images_in_force(deps)
        return [i | {"in_use": i["address"] in in_use} for i in await _images(deps).list()]

    @app.post("/admin/site-images", status_code=201)
    async def upload_site_image(
        deps: D, me: SettingsChanger, body: SiteImageBody
    ) -> dict[str, Any]:
        """Keep an image (PNG, JPEG or WebP, at most 2 MB and 4096 pixels a
        side; metadata removed) and give its address. Nothing is published:
        the site shows it once a section or the brand naming the address is
        proposed and approved by a second person (rules AC00, AC17)."""
        try:
            image = check_upload(body.name, body.data)
        except ImageRefused as exc:
            raise HTTPException(
                status_code=422, detail={"code": exc.code, "message": str(exc)}
            ) from exc
        view, new = await _images(deps).add(image, me.subject, deps.clock())
        in_use = view["address"] in await _images_in_force(deps)
        return view | {"new": new, "in_use": in_use}

    @app.get("/admin/site-images/{file}")
    async def site_image_preview(deps: D, me: SettingsReader, file: ImageFile) -> dict[str, Any]:
        """An uploaded image (base64), for the Office to preview, in use or not."""
        sha256, ext = file.split(".")
        content = await _images(deps).content(sha256, ext)
        if content is None:
            raise HTTPException(status_code=404, detail="no such image")
        return {
            "name": file,
            "mime": IMAGE_KINDS[ext],
            "data": base64.b64encode(content).decode("ascii"),
        }

    @app.put("/admin/policies/{slug}")
    async def propose_policy(
        deps: D,
        me: SettingsChanger,
        slug: Annotated[str, Path(pattern=PAGE_SLUG.pattern)],
        body: PolicyPageBody,
    ) -> dict[str, Any]:
        """A new version of a page: one owner proposes, the other approves;
        traders then accept it again before their next purchase."""
        try:
            page = PolicyPage(slug, body.title, body.body)
        except PolicyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return await propose_setting(deps, me, page, body.reason)

    @app.get("/me/policies/pending")
    async def pending_policies(deps: D, me: Trader) -> list[dict[str, Any]]:
        """The pages in force this login has not accepted yet."""
        return [page_view(p, body=False) for p in await _settings(deps).pending_pages(me.subject)]

    @app.post("/me/policies/{slug}/accept")
    async def accept_policy(
        deps: D,
        me: Trader,
        slug: Annotated[str, Path(pattern=PAGE_SLUG.pattern)],
        body: AcceptPolicyBody,
    ) -> dict[str, Any]:
        """Accept a policy page's version in force (rule AC10); required before buying when a page
        has changed.
        """
        try:
            page = await _settings(deps).accept_page(me.subject, slug, body.version, deps.clock())
        except SettingsError as exc:
            raise _settings_refused(exc) from exc
        return {**page_view(page, body=False), "accepted": True}
