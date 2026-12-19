"""Access tokens: signature, issuer, audience, expiry, subject, key rotation."""

import asyncio
import json
from typing import Any

import httpx
import jwt
import pytest

from propfirm.api.auth import AuthError, JwksKeys, Principal, bearer_token
from tests.auth_rig import KEY, KID, OTHER_KEY, token, verifier


def verify(raw: str) -> Principal:
    return asyncio.run(verifier().verify(raw))


def test_a_valid_token_gives_the_principal() -> None:
    principal = verify(token("abc", ("trader", "staff"), "a@example.com", auth_time=1_793_000_000))
    roles = frozenset({"trader", "staff"})
    expected = Principal("abc", "a@example.com", roles, mfa=True, auth_time=1_793_000_000_000)
    assert principal == expected  # amr: pwd, otp; auth_time in ms
    assert principal.has("staff") and not principal.has("admin")


@pytest.mark.parametrize(
    ("amr", "mfa"),
    [
        (("pwd",), False),
        ((), False),
        (("pwd", "otp"), True),
        (("webauthn",), True),
        (("hwk",), True),
        (("pwd", "OTP"), False),  # exact values only
    ],
)
def test_mfa_comes_from_the_amr_claim(amr: tuple[str, ...], mfa: bool) -> None:
    assert verify(token(amr=amr)).mfa is mfa


def test_a_missing_amr_claim_is_no_mfa() -> None:
    assert verify(token(drop=("amr",))).mfa is False


@pytest.mark.parametrize("raw", ["1793000000", True, -1, 1.5])
def test_a_malformed_auth_time_is_unknown(raw: object) -> None:
    import jwt as pyjwt

    claims = pyjwt.decode(token(), options={"verify_signature": False})
    claims["auth_time"] = raw
    signed = pyjwt.encode(claims, KEY, algorithm="RS256", headers={"kid": KID})
    assert verify(signed).auth_time is None


def test_a_missing_auth_time_is_unknown() -> None:
    assert verify(token(drop=("auth_time",))).auth_time is None


@pytest.mark.parametrize(
    "raw",
    [
        token(expires_in=-120),  # expired beyond the 30 s leeway
        token(audience="account"),  # not issued for the API
        token(issuer="http://evil.example/realms/propfirm"),
        token(key=OTHER_KEY),  # signed by another key under our key id
        token(kid="unknown"),
        token(drop=("sub",)),
        token(drop=("exp",)),
        token(drop=("aud",)),
        jwt.encode({"sub": "x"}, "s" * 32, algorithm="HS256", headers={"kid": KID}),  # HMAC
        "not-a-token",
        "",
    ],
)
def test_invalid_tokens_are_refused(raw: str) -> None:
    with pytest.raises(AuthError):
        verify(raw)


def test_unsigned_token_is_refused() -> None:
    header = {"alg": "none", "kid": KID}
    good = token()
    payload = good.split(".")[1]
    head = jwt.utils.base64url_encode(json.dumps(header).encode()).decode()
    with pytest.raises(AuthError):
        verify(f"{head}.{payload}.")


def test_bearer_header_parsing() -> None:
    assert bearer_token("Bearer abc") == "abc"
    assert bearer_token("bearer  abc ") == "abc"
    for bad in (None, "", "Basic abc", "Bearer", "Bearer   "):
        with pytest.raises(AuthError):
            bearer_token(bad)


def test_jwks_keys_refresh_on_rotation_but_not_on_every_unknown_kid() -> None:
    calls: list[int] = []
    keys: dict[str, Any] = {"keys": []}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, json=keys)

    async def scenario() -> None:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        source = JwksKeys("http://kc/certs", client, min_refresh_s=0, floor_s=0)
        with pytest.raises(AuthError):
            await source.key(KID)  # not published yet
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
        keys["keys"] = [{**jwk, "kid": KID, "use": "sig", "alg": "RS256"}]
        assert await source.key(KID) is not None  # rotated in: one refetch
        assert await source.key(KID) is not None  # cached: no fetch
        assert len(calls) == 2
        limited = JwksKeys("http://kc/certs", client, min_refresh_s=3600)
        for _ in range(5):
            with pytest.raises(AuthError):
                await limited.key("forged")
        assert len(calls) == 3  # one fetch, then rate-limited
        await client.aclose()

    asyncio.run(scenario())


def test_jwks_keys_made_up_ids_do_not_hold_back_a_rotated_key() -> None:
    """L21 (D-15.137): each unknown key id has its own backoff; fetches as a
    whole are at most one a second."""
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
    calls: list[int] = []
    keys: dict[str, Any] = {"keys": []}
    clock = [100.0]

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, json=keys)

    async def scenario() -> None:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        source = JwksKeys("http://kc/certs", client, min_refresh_s=30, now=lambda: clock[0])
        with pytest.raises(AuthError):
            await source.key("made-up-1")  # fetched
        clock[0] += 0.5
        with pytest.raises(AuthError):
            await source.key("made-up-2")  # within the second: not fetched
        assert len(calls) == 1
        keys["keys"] = [{**jwk, "kid": KID, "use": "sig", "alg": "RS256"}]  # rotation
        clock[0] += 1
        assert await source.key(KID) is not None  # on main: refused for 30 s
        assert len(calls) == 2
        clock[0] += 1
        with pytest.raises(AuthError):
            await source.key("made-up-1")  # its own backoff: not fetched again
        assert len(calls) == 2
        await client.aclose()

    asyncio.run(scenario())


def test_jwks_keys_a_removed_key_stops_working_once_the_cache_is_old() -> None:
    """L14 (D-15.137): the cache is fetched again after `max_age_s`; a
    failed fetch keeps the cached keys."""
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
    keys: dict[str, Any] = {"keys": [{**jwk, "kid": KID, "use": "sig", "alg": "RS256"}]}
    down = [False]
    clock = [100.0]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503 if down[0] else 200, json=keys)

    async def scenario() -> None:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        source = JwksKeys("http://kc/certs", client, max_age_s=300, now=lambda: clock[0])
        assert await source.key(KID) is not None
        clock[0] += 301
        down[0] = True
        assert await source.key(KID) is not None  # sign-in server down: cache stands
        clock[0] += 301
        down[0] = False
        keys["keys"] = []  # the key is removed from the realm
        with pytest.raises(AuthError):
            await source.key(KID)  # on main: accepted until a restart
        await client.aclose()

    asyncio.run(scenario())


def test_jwks_keys_requests_arriving_together_wait_for_the_one_fetch() -> None:
    # found in the deployment rehearsal (D-15.30): the first sign-in sends two
    # API calls at once; the second saw a fetch already started, skipped its
    # own and refused the token ("unknown signing key")
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
    calls: list[int] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        await asyncio.sleep(0.05)  # the fetch is still in flight for the second
        return httpx.Response(200, json={"keys": [{**jwk, "kid": KID, "alg": "RS256"}]})

    async def scenario() -> None:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        source = JwksKeys("http://kc/certs", client, min_refresh_s=30)
        first, second = await asyncio.gather(source.key(KID), source.key(KID))
        assert first is not None and second is not None
        assert len(calls) == 1  # one fetch served both
        await client.aclose()

    asyncio.run(scenario())
