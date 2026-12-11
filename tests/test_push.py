"""The push outbox without a database (rule AC12; D-15.42): nothing moves
while push is off; each due notice is encrypted for its browser and its
outcome recorded; the key pair comes from the settings in force."""

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, cast

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from propfirm.customers.notifications import NOTICE_KINDS
from propfirm.customers.push import (
    PAGES,
    PUSH_LINE,
    Due,
    HttpPushSender,
    Pushes,
    PushStore,
    SettingsKeys,
)
from propfirm.customers.webpush import (
    PushError,
    Request,
    SandboxPushSender,
    VapidKeys,
    b64u_encode,
    key_pair,
    point_bytes,
)
from propfirm.settings.extensions import Extension, secret_owner
from propfirm.settings.methods import MethodSecret

TS = 1_765_000_000_000
FCM = "https://fcm.googleapis.com/fcm/send/abc"


def _pair() -> tuple[str, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    private = b64u_encode(key.private_numbers().private_value.to_bytes(32, "big"))
    return b64u_encode(point_bytes(key.public_key())), private


@dataclass
class Browser:
    key: ec.EllipticCurvePrivateKey = field(
        default_factory=lambda: ec.generate_private_key(ec.SECP256R1())
    )
    auth: bytes = b"0123456789abcdef"

    def due(self, ntf: str, kind: str, subject: str, attempts: int = 0) -> Due:
        return Due(
            ntf,
            "PSB00000001",
            kind,
            subject,
            FCM,
            b64u_encode(point_bytes(self.key.public_key())),
            b64u_encode(self.auth),
            attempts,
        )

    def read(self, body: bytes) -> dict[str, Any]:
        """Decrypt as the browser does (RFC 8291)."""
        salt, as_public = body[:16], body[21:86]
        server = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public)
        shared = self.key.exchange(ec.ECDH(), server)
        ua_public = point_bytes(self.key.public_key())

        def hkdf(s: bytes, ikm: bytes, info: bytes, n: int) -> bytes:
            return HKDF(hashes.SHA256(), n, s, info).derive(ikm)

        ikm = hkdf(self.auth, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
        cek = hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
        nonce = hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
        plain = AESGCM(cek).decrypt(nonce, body[86:], None)
        assert plain.endswith(b"\x02")
        loaded: dict[str, Any] = json.loads(plain[:-1])
        return loaded


class FakeStore(PushStore):
    def __init__(self, due: list[Due]) -> None:
        super().__init__(cast(Any, None), "customers")
        self.items = due
        self.recorded: list[tuple[str, str, str, int, dict[str, Any]]] = []
        self.asked = 0

    async def due(self, now: int, limit: int = 100) -> list[Due]:
        self.asked += 1
        return list(self.items)

    async def record(self, ntf: str, psb: str, kind: str, ts: int, detail: dict[str, Any]) -> None:
        self.recorded.append((ntf, psb, kind, ts, detail))


@dataclass
class FixedKeys:
    pair: VapidKeys | None

    async def keys(self) -> VapidKeys | None:
        return self.pair


@dataclass
class Failing:
    name: str = "failing"

    async def send(self, req: Request) -> int:
        raise ConnectionError("down")


def _keys() -> VapidKeys:
    public, private = _pair()
    return key_pair(public, private)


def test_every_alert_opens_a_portal_page_and_the_statement_is_email_only() -> None:
    assert set(PAGES) == set(NOTICE_KINDS) - {"account_statement", "marketing_email"}
    assert all(p.startswith("/") and not p.startswith("//") for p in PAGES.values())


def test_off_without_a_subject_or_keys() -> None:
    browser = Browser()
    store = FakeStore([browser.due("NTF00000001", "payout_update", "Payout sent")])
    sender = SandboxPushSender()
    no_subject = Pushes(store, FixedKeys(_keys()), sender, None)
    assert asyncio.run(no_subject.advance(TS)) == 0
    assert asyncio.run(no_subject.public_key()) is None
    no_keys = Pushes(store, FixedKeys(None), sender, "https://pipridge.test")
    assert asyncio.run(no_keys.advance(TS)) == 0
    assert asyncio.run(no_keys.public_key()) is None
    assert store.asked == 0 and sender.sent == [] and store.recorded == []


def test_each_due_notice_is_encrypted_for_its_browser_and_recorded() -> None:
    browser = Browser()
    keys = _keys()
    store = FakeStore(
        [
            browser.due("NTF00000001", "payout_update", "Payout PO1 sent"),
            browser.due("NTF00000002", "account_breached", "Account breached", attempts=2),
        ]
    )
    sender = SandboxPushSender()
    pushes = Pushes(store, FixedKeys(keys), sender, "https://pipridge.test")
    assert asyncio.run(pushes.public_key()) == keys.public_key
    assert asyncio.run(pushes.advance(TS)) == 2
    first, second = sender.sent
    assert browser.read(first.body) == {
        "body": PUSH_LINE,
        "path": "/payouts",
        "title": "Payout PO1 sent",
    }
    assert browser.read(second.body)["path"] == "/accounts"
    assert first.headers["Urgency"] == "normal" and second.headers["Urgency"] == "high"
    assert first.body[:16] != second.body[:16]  # a fresh salt per message
    assert [(r[0], r[2], r[4]) for r in store.recorded] == [
        ("NTF00000001", "sent", {"attempt": 1, "sender": "sandbox", "status": 201}),
        ("NTF00000002", "sent", {"attempt": 3, "sender": "sandbox", "status": 201}),
    ]


@pytest.mark.parametrize(("status", "kind"), [(201, "sent"), (410, "gone"), (429, "failed")])
def test_the_push_services_answer_is_recorded(status: int, kind: str) -> None:
    store = FakeStore([Browser().due("NTF00000001", "stage_passed", "Stage passed")])
    pushes = Pushes(store, FixedKeys(_keys()), SandboxPushSender(status=status), "https://p.test")
    assert asyncio.run(pushes.advance(TS)) == (kind == "sent")
    assert store.recorded[0][2] == kind


def test_a_send_that_raises_is_a_failure_and_the_rest_go_on() -> None:
    browser = Browser()
    broken = Due("NTF00000001", "PSB00000002", "stage_passed", "Stage passed", FCM, "x", "y", 0)
    store = FakeStore([broken, browser.due("NTF00000002", "stage_passed", "Stage passed")])
    pushes = Pushes(store, FixedKeys(_keys()), Failing(), "https://pipridge.test")
    assert asyncio.run(pushes.advance(TS)) == 0
    assert [(r[2], r[4]["error"]) for r in store.recorded] == [
        ("failed", "PushError"),  # a bad stored key: never reaches the sender
        ("failed", "ConnectionError"),
    ]


@dataclass
class Settings:
    ext: dict[str, Extension]
    sealed: dict[tuple[str, str], MethodSecret]

    async def extensions(self) -> dict[str, Extension]:
        return self.ext

    async def secrets(self) -> dict[tuple[str, str], MethodSecret]:
        return self.sealed


class PlainVault:
    """Keeps the value in the ciphertext field: enough to test the lookup."""

    def open(self, secret: MethodSecret) -> str:
        return secret.ciphertext


def test_the_key_pair_comes_from_the_settings_in_force() -> None:
    public, private = _pair()
    other, _ = _pair()
    sealed = {
        (secret_owner("push"), "private_key"): MethodSecret("ext-push", "private_key", "", private)
    }
    on = {"push": Extension("push", True, public)}

    def keys(ext: dict[str, Extension], secrets: dict[tuple[str, str], MethodSecret]) -> Any:
        return asyncio.run(SettingsKeys(Settings(ext, secrets), PlainVault()).keys())

    assert keys(on, sealed).public_key == public
    assert keys({}, sealed) is None  # never switched on
    assert keys({"push": Extension("push", False, public)}, sealed) is None
    assert keys(on, {}) is None  # no private key approved
    assert keys({"push": Extension("push", True, other)}, sealed) is None  # not a pair


def test_the_push_slot_takes_a_public_key_only() -> None:
    public, _ = _pair()
    assert Extension("push", True, public).provider == "webpush"
    with pytest.raises(Exception, match="webpush"):
        Extension("push", True, "BAD")


class Recording:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def post(self, url: str, **kw: Any) -> Any:
        self.calls.append({"url": url, **kw})

        @dataclass
        class Response:
            status_code: int = 201

        return Response()


def test_the_http_sender_posts_only_to_push_services_and_follows_no_redirect() -> None:
    client = Recording()
    sender = HttpPushSender(cast(Any, client))
    ok = Request(FCM, {"TTL": "86400"}, b"x")
    assert asyncio.run(sender.send(ok)) == 201
    assert client.calls[0]["follow_redirects"] is False and client.calls[0]["content"] == b"x"
    with pytest.raises(PushError):
        asyncio.run(sender.send(Request("https://169.254.169.254/latest", {}, b"x")))
    assert len(client.calls) == 1
