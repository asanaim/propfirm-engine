"""Who is calling: Keycloak access tokens, verified locally.

Every request except the public ones (/health, /catalogue, /access) carries
`Authorization: Bearer <access token>` from Keycloak. The API checks the
token itself: RS256 signature against the realm's published keys, issuer,
audience ("propfirm-api"), expiry and subject. Roles come from the realm
roles in the token: `trader` (default for self-registered users), `staff`
(employees) and `admin`; what each may see is decided in `propfirm.api.common`,
for employees by the staff directory (`propfirm.staff`).

The app a token was issued to (`azp`) binds it (D-14.19): a portal token
is refused on staff endpoints and a back-office token on trader endpoints,
so a session taken from one app is no key to the other (`AppClients`).

Keys are fetched from the realm's JWKS address and cached; an unknown key
id triggers one refetch (Keycloak key rotation), at most every 30 seconds,
so a stream of forged key ids cannot hammer Keycloak.
"""

import asyncio
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
import jwt

ALGORITHMS = ["RS256"]
LEEWAY_S = 30  # clock difference tolerated between Keycloak and the API


@dataclass(frozen=True, slots=True)
class AppClients:
    """Which OIDC clients may call which side of the API (D-14.19)."""

    portal: frozenset[str]  # trader endpoints
    office: frozenset[str]  # staff endpoints


class AuthError(Exception):
    """The request carries no valid access token."""


# `amr` values (RFC 8176, and Keycloak's) that prove a second factor; the
# realm must add the claim to access tokens (an "amr" mapper).
SECOND_FACTORS = frozenset({"otp", "mfa", "hwk", "swk", "webauthn", "sms"})


@dataclass(frozen=True, slots=True)
class Principal:
    subject: str  # Keycloak user id: the login identity, mapped to one CIF
    email: str | None
    roles: frozenset[str]
    mfa: bool = False  # the login used a second factor (token claim `amr`)
    auth_time: int | None = None  # ms UTC: when the user last authenticated (`auth_time`)
    client: str | None = None  # the app the token was issued to (`azp`, OIDC authorized party)
    # the outside sign-in used (Google), or None for a pipridge password:
    # Keycloak's `identity_provider` session note, as the `idp` claim
    idp: str | None = None

    def has(self, role: str) -> bool:
        return role in self.roles


class KeySource(Protocol):
    async def key(self, kid: str) -> Any: ...


class StaticKeys:
    """Fixed keys (tests, or keys pinned by configuration)."""

    def __init__(self, keys: Mapping[str, Any]) -> None:
        self._keys = dict(keys)

    async def key(self, kid: str) -> Any:
        found = self._keys.get(kid)
        if found is None:
            raise AuthError("unknown signing key")
        return found


class JwksKeys:
    """The realm's published keys, cached; refetched for an unknown key id.

    One fetch at a time: a request that arrives while a fetch is in flight
    waits for it rather than refusing the token (D-15.30).

    D-15.137 (audit L14, L21):
    - each unknown key id has its own backoff (`min_refresh_s`), so tokens
      with made-up key ids no longer hold back a newly rotated real key;
      fetches as a whole are at most one a `floor_s` (default 1 s), so they
      cannot flood the sign-in server either;
    - the cache is fetched again once it is `max_age_s` old (default 300 s),
      so a key removed from the realm stops being accepted within that time
      rather than at the next restart. If that fetch fails the cached keys
      stand: an outage of the sign-in server does not sign everyone out."""

    MAX_TRIED = 1_000

    def __init__(
        self,
        url: str,
        client: httpx.AsyncClient,
        min_refresh_s: float = 30,
        *,
        floor_s: float = 1.0,
        max_age_s: float = 300.0,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self._url = url
        self._client = client
        self._keys: dict[str, Any] = {}
        self._fetched_at = float("-inf")
        self._min_refresh_s = min_refresh_s
        self._floor_s = floor_s
        self._max_age_s = max_age_s
        self._now = now
        self._tried: dict[str, float] = {}  # unknown key id -> its last fetch
        self._lock = asyncio.Lock()

    async def key(self, kid: str) -> Any:
        if kid not in self._keys or self._stale():
            async with self._lock:
                if kid not in self._keys:
                    if self._may_try(kid):
                        await self._refresh()
                elif self._stale():
                    try:
                        await self._refresh()
                    except httpx.HTTPError, ValueError, KeyError:
                        logging.getLogger(__name__).exception("signing keys not refreshed")
        found = self._keys.get(kid)
        if found is None:
            raise AuthError("unknown signing key")
        return found

    def _stale(self) -> bool:
        return self._now() - self._fetched_at >= self._max_age_s

    def _may_try(self, kid: str) -> bool:
        now = self._now()
        if now - self._fetched_at < self._floor_s:
            return False
        if now - self._tried.get(kid, float("-inf")) < self._min_refresh_s:
            return False
        if len(self._tried) >= self.MAX_TRIED:
            self._tried.clear()
        self._tried[kid] = now
        return True

    async def _refresh(self) -> None:
        self._fetched_at = self._now()
        response = await self._client.get(self._url, timeout=5.0)
        response.raise_for_status()
        keys: dict[str, Any] = {}
        for jwk in response.json().get("keys", []):
            if jwk.get("use", "sig") == "sig" and jwk.get("alg", "RS256") in ALGORITHMS:
                keys[jwk["kid"]] = jwt.PyJWK(jwk).key
        self._keys = keys


class TokenVerifier:
    def __init__(self, issuer: str, audience: str, keys: KeySource) -> None:
        self._issuer = issuer
        self._audience = audience
        self._keys = keys

    async def verify(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise AuthError("malformed token") from exc
        if header.get("alg") not in ALGORITHMS or not isinstance(header.get("kid"), str):
            raise AuthError("unsupported token")
        key = await self._keys.key(header["kid"])
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=ALGORITHMS,
                audience=self._audience,
                issuer=self._issuer,
                leeway=LEEWAY_S,
                options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            )
        except jwt.PyJWTError as exc:
            raise AuthError(f"invalid token: {exc}") from exc
        subject = claims["sub"]
        if not isinstance(subject, str) or not subject:
            raise AuthError("token has no subject")
        realm = claims.get("realm_access") or {}
        roles = realm.get("roles") if isinstance(realm, dict) else None
        email = claims.get("email")
        amr = claims.get("amr")
        methods = {m for m in amr if isinstance(m, str)} if isinstance(amr, list) else set()
        raw_time = claims.get("auth_time")
        auth_time: int | None = None
        if isinstance(raw_time, int) and not isinstance(raw_time, bool) and raw_time >= 0:
            auth_time = raw_time * 1000
        return Principal(
            subject=subject,
            email=email if isinstance(email, str) else None,
            roles=frozenset(r for r in roles or () if isinstance(r, str)),
            mfa=bool(methods & SECOND_FACTORS),
            auth_time=auth_time,
            client=azp if isinstance(azp := claims.get("azp"), str) and azp else None,
            idp=idp if isinstance(idp := claims.get("idp"), str) and idp else None,
        )


def bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise AuthError("missing bearer token")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AuthError("missing bearer token")
    return token.strip()
