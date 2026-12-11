"""Web Push (rule AC12, D-15.42): RFC 8291 encryption checked against the
RFC's own example, VAPID tokens (RFC 8292), the key pair check and the
push service addresses the server may call."""

import json

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from propfirm.customers.webpush import (
    MAX_PLAINTEXT,
    PushError,
    SandboxPushSender,
    Subscription,
    b64u_decode,
    b64u_encode,
    encrypt,
    endpoint_allowed,
    key_pair,
    message,
    outcome,
    point_bytes,
    private_scalar,
    public_point,
    request,
    subject_from,
    vapid_header,
)

# RFC 8291, section 5 and appendix A
PLAINTEXT = b"When I grow up, I want to be a watermelon"
AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"  # pragma: allowlist secret
AS_PUBLIC = (
    "BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIg"  # pragma: allowlist secret
    "Dll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"  # pragma: allowlist secret
)
UA_PRIVATE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"  # pragma: allowlist secret
UA_PUBLIC = (
    "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcx"  # pragma: allowlist secret
    "aOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"  # pragma: allowlist secret
)
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"  # pragma: allowlist secret
SALT = "DGv6ra1nlYgDCS1FRnbzlw"  # pragma: allowlist secret
EXPECTED = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27ml"  # pragma: allowlist secret
    "mlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPT"  # pragma: allowlist secret
    "pK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"  # pragma: allowlist secret
)
FCM = "https://fcm.googleapis.com/fcm/send/abc:DEF_123"


def test_encryption_matches_the_rfc_example() -> None:
    server = private_scalar(AS_PRIVATE)
    body = encrypt(PLAINTEXT, b64u_decode(UA_PUBLIC), b64u_decode(AUTH), b64u_decode(SALT), server)
    assert b64u_encode(body) == EXPECTED


def test_the_browser_can_read_it() -> None:
    """Decrypting with the browser's private key gives the text back (the
    receiving side of RFC 8291, written out here for the test only)."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    def hkdf(salt: bytes, ikm: bytes, info: bytes, n: int) -> bytes:
        return HKDF(algorithm=hashes.SHA256(), length=n, salt=salt, info=info).derive(ikm)

    browser = ec.generate_private_key(ec.SECP256R1())
    server = ec.generate_private_key(ec.SECP256R1())
    auth, salt = bytes(range(16)), bytes(range(16, 32))
    ua_public = point_bytes(browser.public_key())
    body = encrypt(b"payout sent", ua_public, auth, salt, server)
    assert body[:16] == salt and int.from_bytes(body[16:20], "big") == 4096 and body[20] == 65
    as_public = body[21:86]
    server_public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public)
    shared = browser.exchange(ec.ECDH(), server_public)
    ikm = hkdf(auth, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    assert AESGCM(cek).decrypt(nonce, body[86:], None) == b"payout sent\x02"


def test_message_size_and_secret_lengths_are_checked() -> None:
    server = private_scalar(AS_PRIVATE)
    ua, auth, salt = b64u_decode(UA_PUBLIC), b64u_decode(AUTH), b64u_decode(SALT)
    with pytest.raises(PushError):
        encrypt(b"x" * (MAX_PLAINTEXT + 1), ua, auth, salt, server)
    with pytest.raises(PushError):
        encrypt(b"x", ua, auth[:15], salt, server)


def test_keys_are_checked() -> None:
    assert b64u_encode(point_bytes(public_point(AS_PUBLIC))) == AS_PUBLIC
    for bad in ("", "BP4z+", "A" * 87, AS_PUBLIC[:-2], "not base64!"):
        with pytest.raises(PushError):
            public_point(bad)
    for bad in ("", "AAAA", "A" * 43, AS_PRIVATE + "AA"):  # zero is not a key
        with pytest.raises(PushError):
            private_scalar(bad)
    pair = key_pair(AS_PUBLIC, AS_PRIVATE)
    assert pair.public_key == AS_PUBLIC
    assert AS_PRIVATE not in repr(pair)
    with pytest.raises(PushError, match="does not match"):
        key_pair(UA_PUBLIC, AS_PRIVATE)


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        (FCM, True),
        ("https://updates.push.services.mozilla.com/wpush/v2/gAAAA", True),
        ("https://web.push.apple.com/QGuQyavXutnMH", True),
        ("https://wns2-db5p.notify.windows.com/w/?token=BQYAAA", True),
        ("http://fcm.googleapis.com/fcm/send/x", False),
        ("https://fcm.googleapis.com:8443/fcm/send/x", False),
        ("https://user:pw@fcm.googleapis.com/fcm/send/x", False),  # pragma: allowlist secret
        ("https://fcm.googleapis.com.evil.example/x", False),
        ("https://notify.windows.com.evil.example/x", False),
        ("https://evilnotify.windows.com/x", False),
        ("https://169.254.169.254/latest", False),
        ("https://localhost/x", False),
        ("https://FCM.googleapis.com/x", True),  # host names have no case
        ("https://fcm.googleapis.com/x y", False),
        ("https://fcm.googleapis.com/" + "a" * 2100, False),
        ("https://[::1]/x", False),
        ("not a url", False),
    ],
)
def test_only_known_push_services_are_called(url: str, ok: bool) -> None:
    assert endpoint_allowed(url) is ok


def test_vapid_token() -> None:
    keys = key_pair(AS_PUBLIC, AS_PRIVATE)
    header = vapid_header(FCM, keys, "https://pipridge.example", 1_765_000_000)
    assert header.startswith("vapid t=") and header.endswith(f", k={AS_PUBLIC}")
    token = header[len("vapid t=") : header.index(",")]
    claims = jwt.decode(
        token,
        keys.private.public_key(),
        algorithms=["ES256"],
        audience="https://fcm.googleapis.com",
        options={"verify_exp": False},
    )
    assert claims == {
        "aud": "https://fcm.googleapis.com",
        "exp": 1_765_000_000 + 12 * 3600,
        "sub": "https://pipridge.example",
    }


def test_the_contact_is_the_portals_https_address() -> None:
    assert subject_from("https://app.pipridge.example/path") == "https://app.pipridge.example"
    assert subject_from("http://localhost:8080") is None
    assert subject_from(None) is None
    assert subject_from("") is None


def test_a_request_is_ready_to_send() -> None:
    keys = key_pair(AS_PUBLIC, AS_PRIVATE)
    sub = Subscription(FCM, UA_PUBLIC, AUTH)
    text = message("Payout PO00000001: sent", "Open the portal for the details.", "/payouts")
    assert json.loads(text) == {
        "body": "Open the portal for the details.",
        "path": "/payouts",
        "title": "Payout PO00000001: sent",
    }
    req = request(
        sub,
        text,
        keys,
        "https://pipridge.example",
        1,
        b64u_decode(SALT),
        private_scalar(UA_PRIVATE),
    )
    assert req.endpoint == FCM
    assert req.headers["Content-Encoding"] == "aes128gcm"
    assert req.headers["TTL"] == "86400"
    assert req.body[:16] == b64u_decode(SALT)
    with pytest.raises(PushError):
        request(
            Subscription("https://example.com/x", UA_PUBLIC, AUTH),
            text,
            keys,
            "https://pipridge.example",
            1,
            b64u_decode(SALT),
            private_scalar(UA_PRIVATE),
        )
    with pytest.raises(PushError):
        message("t", "b", "https://evil.example/")
    with pytest.raises(PushError):
        message("t", "b", "//evil.example/")


def test_subscriptions_are_checked() -> None:
    Subscription(FCM, UA_PUBLIC, AUTH).check()
    with pytest.raises(PushError):
        Subscription(FCM, UA_PUBLIC, "AAAA").check()
    with pytest.raises(PushError):
        Subscription(FCM, AS_PRIVATE, AUTH).check()


def test_outcomes() -> None:
    assert [outcome(s) for s in (201, 202, 404, 410, 413, 429, 500)] == [
        "sent",
        "sent",
        "gone",
        "gone",
        "failed",
        "failed",
        "failed",
    ]


def test_the_sandbox_sends_nothing() -> None:
    import asyncio

    sender = SandboxPushSender()
    keys = key_pair(AS_PUBLIC, AS_PRIVATE)
    req = request(
        Subscription(FCM, UA_PUBLIC, AUTH),
        b"{}",
        keys,
        "https://pipridge.example",
        1,
        b64u_decode(SALT),
        private_scalar(UA_PRIVATE),
    )
    assert asyncio.run(sender.send(req)) == 201
    assert sender.sent == [req]
