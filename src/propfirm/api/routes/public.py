"""The public site: health, catalogue, site text, pages for search engines."""

import re
from decimal import Decimal
from fractions import Fraction
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse, Response

from propfirm.api import common  # _engine_conditions through the module: tests replace it
from propfirm.api.common import (
    D,
    ImageFile,
    _images,
    _images_in_force,
    _mode,
    _policy,
    _settings,
    _sign_in,
    _site_values,
    _trading_notices,
)
from propfirm.api.deps import (
    Deps,
    header_country,
)
from propfirm.api.views import (
    page_view,
    product_view,
)
from propfirm.customers.chooser import chooser_view
from propfirm.customers.reserve import limits
from propfirm.market.symbols import AssetClass
from propfirm.policy import (
    TrackingPolicy,
    percent_text,
)
from propfirm.rules.products import KIND_WORDS
from propfirm.seo import (
    ProductText,
    body_html,
    dollars,
    head_html,
    meta,
    robots_txt,
    sitemap_xml,
)
from propfirm.settings.brand import DEFAULT as DEFAULT_BRAND
from propfirm.settings.brand import FONTS
from propfirm.settings.brand import public_view as brand_view
from propfirm.settings.extensions import public_view
from propfirm.settings.images import FILE as IMAGE_FILE
from propfirm.settings.images import KINDS as IMAGE_KINDS
from propfirm.settings.languages import DEFAULT as DEFAULT_LANGUAGE
from propfirm.settings.languages import public_list as languages_view
from propfirm.settings.overlay import PAGE_SLUG
from propfirm.settings.sign_in import ordered
from propfirm.settings.site import (
    mode_json,
    rendered,
    with_built_in,
)
from propfirm.trading.hours import ALWAYS, TradingHours


async def _public_site(deps: Deps, lang: str | None = None) -> dict[str, Any]:
    """The approved sections as the public site shows them, and the site's
    own words of a page section not yet approved (D-15.40); testimonials
    filled from the traders' own records, those withdrawn left out."""
    values = await _site_values(deps)
    approved = await _settings(deps).site() if deps.settings is not None else {}
    sections = with_built_in(approved)
    words: dict[str, str] = {}
    if lang is not None and lang != DEFAULT_LANGUAGE and deps.settings is not None:
        chosen_language = (await deps.settings.languages()).get(lang)
        if chosen_language is not None and chosen_language.enabled:
            words = dict(chosen_language.texts)
    site = {name: rendered(s, values, words) for name, s in sorted(sections.items())}
    chosen = site.get("testimonials")
    if chosen is not None:
        ids = [int(i["testimonial"]) for i in chosen["items"]]
        found = {} if deps.claims is None else await deps.claims.shown(ids)
        chosen["items"] = [found[i] | {"id": i} for i in ids if i in found]
    return site


# --- policy pages (rule AC10) ------------------------------------------------------

# --- the public site for search engines and link previews (D10, AC11) ----------


def _base_url(deps: Deps, request: Request) -> str:
    """The portal's address: configured, else as the web server forwarded it."""
    if deps.public_url:
        return deps.public_url.rstrip("/")
    host = request.headers.get("x-forwarded-host") or "localhost:5173"
    scheme = request.headers.get("x-forwarded-proto") or "http"
    if not re.fullmatch(r"[A-Za-z0-9.-]+(:[0-9]{1,5})?", host) or scheme not in (
        "http",
        "https",
    ):
        return "http://localhost:5173"
    return f"{scheme}://{host}"


async def _seo_inputs(deps: Deps) -> tuple[dict[str, Any], list[Any]]:
    site = await _public_site(deps)
    pages = await _settings(deps).latest_pages() if deps.settings is not None else []
    return site, pages


SEO_PATH = Annotated[str, Query(max_length=2000)]  # any path: unknown ones are private


CLOSURES_AHEAD_MS = 60 * 86_400_000  # holiday closures listed on the symbols page


def _hours_view(hours: TradingHours, now: int) -> dict[str, Any]:
    """A symbol's trading hours for the symbols page (D-15.84): the weekly
    schedule in New York time, whether it is open now, when that next
    changes (ms UTC; None: not in the next 16 days), and the holiday
    closures that end within the next 60 days, as [from, to) ms UTC."""
    return {
        **hours.view(),
        "zone": "America/New_York",
        "open_now": hours.is_open(now),
        "next_change": hours.next_change(now),
        "closures": [[a, b] for a, b in hours.closures if b > now and a < now + CLOSURES_AHEAD_MS],
    }


def register(app: FastAPI) -> None:
    """Add these routes to `app` (`propfirm.api.app.create_app`)."""
    # --- public -----------------------------------------------------------------------

    @app.get("/health")
    async def health(deps: D) -> dict[str, Any]:
        """Liveness for monitors: ok, and the sequence number of the journal's last entry (None
        before the first).
        """
        head = await deps.live.head()
        return {"status": "ok", "journal_seq": head["seq"] if head else None}

    @app.get("/tools/instruments")
    async def tool_instruments(deps: D) -> list[dict[str, Any]]:
        """What the public trading calculators need per symbol: contract size,
        leverage, quote currency, the size of one pip (forex: the fourth
        decimal, or the second for JPY pairs; others: one point) and the
        overnight swap. No prices: those are licensed to signed-in users
        only. `hours` (D-15.84): the trading hours, open now or not, and when
        that changes.

        `swap` (D-15.71) is the swap in force, or None for a symbol with
        none: the annual charge rate per side as exact percent text, and the
        nights each 17:00 New York close charges by its New York weekday,
        Monday first (`propfirm.trading.swaps`). Swap rates change at once
        (no notice), so the policy's own terms are shown."""
        out = []
        now = deps.clock()
        held = (await common._engine_conditions(deps)).get("symbols", {})
        for i in (await _policy(deps)).trading.instruments:
            forex = i.symbol.asset_class == AssetClass.FOREX
            places = i.digits - 1 if forex else i.digits
            leverage, commission = i.leverage, i.commission
            close_only = i.close_only
            if i.name in held:  # rule AC03: a change not yet in force is not shown
                leverage = Fraction(held[i.name]["leverage"])
                commission = Fraction(held[i.name]["commission"])
                close_only = held[i.name].get("close_only") == "yes"
            pct = Decimal(commission.numerator * 100) / Decimal(commission.denominator)
            out.append(
                {
                    "symbol": i.name,
                    "asset_class": str(i.symbol.asset_class),
                    "digits": i.digits,
                    "contract_size": i.contract_size,
                    "leverage": f"{leverage.numerator}/{leverage.denominator}",
                    "quote_currency": i.quote_currency,
                    "pip": f"{Decimal(1).scaleb(-places):f}",
                    "pip_name": "pip" if forex else "point",
                    # charged once when a position opens, as a share of the notional
                    "commission_percent": f"{pct.normalize():f}",
                    "close_only": close_only,  # being removed (rule AC03)
                    "swap": None
                    if i.swap is None
                    else {
                        "long_percent": percent_text(i.swap.long_rate),
                        "short_percent": percent_text(i.swap.short_rate),
                        "nights": list(i.swap.nights),
                    },
                    "hours": _hours_view(i.hours or ALWAYS, now),
                }
            )
        return out

    @app.get("/catalogue")
    async def catalogue(deps: D) -> list[dict[str, Any]]:
        """Products on sale: sizes on sale, prices, terms, targets and loss
        limits (review D4: products and sizes switched off are not shown)."""
        policy = await _policy(deps)
        on_sale = [p for p in policy.products if policy.catalogue.on_sale(p)]
        return [product_view(p, policy.catalogue, policy.addons) for p in on_sale]

    @app.get("/access")
    async def access(deps: D) -> dict[str, Any]:
        """The minimum age to register (country gating is admin-only)."""
        return {"min_age": (await _policy(deps)).access.min_age}

    # --- the website's text (rules AC07, AC08) ------------------------------------------

    @app.get("/site")
    async def site(deps: D, lang: str | None = None) -> dict[str, Any]:
        """The home page text approved for each section (sections not edited
        are absent: the site keeps its own wording; the About and payouts
        pages' own words are served here, D-15.40), with every product figure
        filled from the products and policy in force (public). With `lang`, a
        language switched on, each text with an approved translation is
        shown translated (rule AC18); figures are filled after."""
        return await _public_site(deps, lang)

    @app.get("/site/extensions")
    async def site_extensions(deps: D) -> dict[str, Any]:
        """Live chat, captcha and analytics switched on, with their public
        ids (public; rule AC22). Never a secret."""
        found = {} if deps.settings is None else await deps.settings.extensions()
        return public_view(found)

    @app.get("/site/status")
    async def site_status(deps: D) -> dict[str, Any]:
        """Whether the site is under maintenance and registration is open
        (rule AC17, public); the pages' text is in `/site`."""
        mode = await _mode(deps)
        delayed, since = False, None
        if deps.reserve is not None:
            delayed = limits(await deps.reserve.state()).payouts_delayed
            since = await deps.reserve.since() if delayed else None
        return {
            **mode_json(mode),
            # rule AC03: shown on every page until a week after the change
            "trading_notices": [
                n
                for n in await _trading_notices(deps)
                if n["effective_at"] > deps.clock() - 7 * 86_400_000
            ],
            "registering": mode.registering,
            "selling": mode.selling,
            # rule AC26 (D-15.44): the ways the sign-in page offers
            "sign_in": ordered((await _sign_in(deps)).on),
            # D-14.23: a delay is published, never silent
            "payouts_delayed": delayed,
            "payouts_delayed_since": since,
        }

    @app.get("/site/tracking")
    async def tracking(request: Request, deps: D) -> JSONResponse:
        """Whether this visitor is asked before the portal keeps where the
        visit came from (owner decision 12 Dec 2026; D-15.58; public). The
        country is the proxy's (`PROPFIRM_COUNTRY_HEADER`), never one the
        browser names; with no proxy country the policy's `ask_unknown`
        decides. While no policy is loaded the default applies, which asks
        EU and UK visitors and those whose country is unknown. Not stored:
        the answer differs per visitor, and no country is kept."""
        policy = TrackingPolicy() if deps.policy is None else (await deps.policy.current()).tracking
        country = header_country(request.headers, deps.country_header)
        return JSONResponse(
            {"ask": policy.asks(country), "remember_days": policy.remember_days},
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/site/chooser")
    async def chooser(deps: D) -> dict[str, Any]:
        """The "Help me choose" questions on the challenges page (build plan
        section 10, D-15.51): the answers offered and, for every
        combination, one product and size on sale, with why it differs
        from the answers (public).

        Read from the products and sizes on sale and their list prices;
        `on` is false, with no questions, when switched off or nothing is
        on sale. Advice only: an order placed from it is checked as any
        other."""
        policy = await _policy(deps)
        return chooser_view(policy.products, policy.catalogue, policy.chooser)

    @app.get("/site/brand")
    async def site_brand(deps: D) -> dict[str, Any]:
        """The brand in force (rule AC30, public): name, colours, font, logos,
        and the tokens the portal sets (null: the built-in look)."""
        brand = None if deps.settings is None else await deps.settings.brand()
        return {**brand_view(brand), "fonts": list(FONTS)}

    @app.get("/site/languages")
    async def site_languages(deps: D) -> list[dict[str, str]]:
        """The language picker (rule AC18, public): English first, then each
        language switched on."""
        found = {} if deps.settings is None else await deps.settings.languages()
        return languages_view(found)

    @app.get("/site/languages/{code}")
    async def site_language(deps: D, code: str) -> dict[str, Any]:
        """A language's approved translations of the texts the portal shows
        (public). English needs none; a language switched off is not served."""
        found = {} if deps.settings is None else await deps.settings.languages()
        lang = found.get(code)
        if code == DEFAULT_LANGUAGE:
            return {"code": code, "direction": "ltr", "texts": {}}
        if lang is None or not lang.enabled:
            raise HTTPException(
                status_code=404, detail={"code": "not_found", "message": "no such language"}
            )
        return {"code": code, "direction": lang.direction, "texts": lang.translated()}

    @app.get("/site/images/{file}")
    async def public_site_image(deps: D, file: ImageFile) -> Response:
        """An uploaded image, served only while an approved setting in force
        names it (public; rule AC17). Its address names its content, so it
        never changes; it is cached for a day, so one taken out of use stops
        being shown within that."""
        if not IMAGE_FILE.match(file) or f"/api/site/images/{file}" not in (
            await _images_in_force(deps)
        ):
            raise HTTPException(status_code=404, detail="no such image")
        sha256, ext = file.split(".")
        content = await _images(deps).content(sha256, ext)
        if content is None:
            raise HTTPException(status_code=404, detail="no such image")
        return Response(
            content,
            media_type=IMAGE_KINDS[ext],
            headers={
                "Cache-Control": "public, max-age=86400",
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/seo/head")
    async def seo_head(deps: D, request: Request, path: SEO_PATH) -> Response:
        """The page's title, description, robots, canonical link and social
        card, for the web server to put in its <head> (public)."""
        site, pages = await _seo_inputs(deps)
        slugs = [p.slug for p in pages]
        brand = None if deps.settings is None else await deps.settings.brand()
        name = (brand or DEFAULT_BRAND).name  # rule AC30
        m = meta(path, site.get("seo"), slugs, {p.slug: p.title for p in pages}, name)
        return Response(head_html(path, m, _base_url(deps, request), name), media_type="text/html")

    @app.get("/seo/body")
    async def seo_body(deps: D, path: SEO_PATH) -> Response:
        """The page's text before any script runs (public pages only)."""
        policy = await _policy(deps)
        site, pages = await _seo_inputs(deps)
        products = []
        for p in policy.products:
            if not policy.catalogue.on_sale(p):
                continue
            first = p.rule_sets[0]
            target = (
                "no profit target"
                if first.profit_target is None
                else f"{percent_text(first.profit_target)}% profit target"
            )
            kind = KIND_WORDS[first.max_loss_kind]
            rules = (
                f"{target}, {percent_text(first.daily_loss)}% daily loss, "
                f"{percent_text(first.max_loss)}% {kind}maximum loss"
            )
            sizes = tuple((dollars(s), dollars(c)) for s, c in policy.catalogue.sizes(p))
            products.append(ProductText(p.name, percent_text(p.profit_split) or "", sizes, rules))
        split = max(
            (p.profit_split for p in policy.products if policy.catalogue.on_sale(p)), default=None
        )
        page = None
        if path.startswith("/legal/"):
            found = next((p for p in pages if p.slug == path[len("/legal/") :]), None)
            page = (found.title, found.body) if found else None
        text = body_html(
            path,
            site,
            products,
            percent_text(split) or "" if split is not None else "",
            page,
            [p.slug for p in pages],
        )
        return Response(text, media_type="text/html")

    @app.get("/sitemap.xml")
    async def sitemap(deps: D, request: Request) -> Response:
        """The public pages, for search engines (an editor's noindex left out)."""
        site, pages = await _seo_inputs(deps)
        seo = site.get("seo") or {}
        hidden = [i.get("path", "") for i in seo.get("items", []) if i.get("robots") == "noindex"]
        xml = sitemap_xml(_base_url(deps, request), [p.slug for p in pages], hidden)
        return Response(xml, media_type="application/xml")

    @app.get("/robots.txt")
    async def robots(deps: D, request: Request) -> Response:
        """The crawler rules for the public site, with this site's address in the sitemap line."""
        return Response(robots_txt(_base_url(deps, request)), media_type="text/plain")

    @app.get("/policies")
    async def policies(deps: D) -> list[dict[str, Any]]:
        """The policy pages in force (public): their latest versions."""
        return [page_view(p, body=False) for p in await _settings(deps).latest_pages()]

    @app.get("/policies/{slug}")
    async def policy_page(
        deps: D,
        slug: Annotated[str, Path(pattern=PAGE_SLUG.pattern)],
        version: Annotated[int | None, Query(ge=1)] = None,
    ) -> dict[str, Any]:
        """One page: the version in force, or an earlier one (public)."""
        versions = (await _settings(deps).pages()).get(slug, [])
        if version is not None:
            versions = [v for v in versions if v.version == version]
        if not versions:
            raise HTTPException(status_code=404, detail="unknown policy page")
        return page_view(versions[-1], body=True)
