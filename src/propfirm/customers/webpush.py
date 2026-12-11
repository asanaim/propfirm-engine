"""Web Push, the browser's own notifications (rule AC12; D-15.42).

A trader who allows notifications in the portal gives the browser's push
address (an endpoint at the browser maker's push service) and two keys.
The firm sends each message encrypted for that browser alone (RFC 8291,
`aes128gcm`), signed with the firm's key pair (VAPID, RFC 8292), so the
push service carries text it cannot read. No provider account, no fee.

The key pair is the firm's: an owner approves the private key (a secret,
rule AC14) and a second admin switches the `push` extension on with the
public key (rules AC16, AC22). Until both are in force nothing is sent.

Only the push services of the browsers in use are ever called (an
endpoint elsewhere is refused at subscription and again before sending),
so a stored address cannot point the server at another host.

Nothing here reads a clock: the caller passes the time (the VAPID token's
expiry is the one time the message depends on).
"""

import base64
import binascii
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urlsplit

import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

RECORD_SIZE = 4096  # one record: the whole message fits in it
MAX_PLAINTEXT = 3000  # push services take at most 4,096 bytes in all
TTL_S = 86_400  # a message a push service could not deliver in a day is dropped
TOKEN_S = 12 * 3600  # a VAPID token's lifetime (RFC 8292 allows up to 24 hours)
MAX_ENDPOINT = 2048
_B64U = re.compile(r"[A-Za-z0-9_-]+")

# the push services of the browsers traders use: Chrome and other Chromium
# browsers (Google), Firefox (Mozilla), Safari (Apple), Edge (Microsoft)
PUSH_HOSTS = frozenset(
    {"fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com"}
)
PUSH_HOST_SUFFIXES = (".notify.windows.com",)


class PushError(ValueError):
    """A key, an address or a message that cannot be used."""


def b64u_decode(text: str) -> bytes:
    """base64url without padding, as browsers and RFC 8292 write it; any
    other character is refused."""
    if not _B64U.fullmatch(text):
        raise PushError("not base64url")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as exc:
        raise PushError("not base64url") from exc


def b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def public_point(text: str) -> ec.EllipticCurvePublicKey:
    """A P-256 public key in uncompressed form (65 bytes), base64url."""
    raw = b64u_decode(text)
    if len(raw) != 65 or raw[0] != 4:
        raise PushError("a public key is an uncompressed P-256 point")
    try:
        return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
    except ValueError as exc:
        raise PushError("not a point on P-256") from exc


def private_scalar(text: str) -> ec.EllipticCurvePrivateKey:
    """A P-256 private key as its 32-byte scalar, base64url."""
    raw = b64u_decode(text)
    if len(raw) != 32:
        raise PushError("a private key is 32 bytes")
    value = int.from_bytes(raw, "big")
    try:
        return ec.derive_private_key(value, ec.SECP256R1())
    except ValueError as exc:
        raise PushError("not a P-256 private key") from exc


def point_bytes(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )


@dataclass(frozen=True, slots=True)
class VapidKeys:
    """The firm's key pair; the private key never leaves this object."""

    public_key: str  # base64url, as the portal hands it to the browser
    private: ec.EllipticCurvePrivateKey = field(repr=False)


def key_pair(public_key: str, private_key: str) -> VapidKeys:
    """The pair, checked: the private key must give the public key, so a
    mismatch is found before any browser subscribes to the wrong key."""
    private = private_scalar(private_key)
    if b64u_encode(point_bytes(private.public_key())) != public_key:
        raise PushError("the private key does not match the public key")
    return VapidKeys(public_key, private)


def endpoint_allowed(url: str) -> bool:
    """Only HTTPS addresses at a known push service, on the default port,
    with no user name or password."""
    if len(url) > MAX_ENDPOINT or any(c.isspace() for c in url):
        return False
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    host = parts.hostname or ""
    return (
        parts.scheme == "https"
        and parts.netloc.lower() == host
        and port is None
        and parts.username is None
        and (host in PUSH_HOSTS or host.endswith(PUSH_HOST_SUFFIXES))
    )


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(
    plaintext: bytes,
    ua_public: bytes,
    auth_secret: bytes,
    salt: bytes,
    server: ec.EllipticCurvePrivateKey,
) -> bytes:
    """RFC 8291 message encryption, one `aes128gcm` record (RFC 8188).
    `server` is a fresh key pair per message and `salt` 16 fresh random
    bytes, both from the caller; the same inputs give the same bytes."""
    if len(plaintext) > MAX_PLAINTEXT:
        raise PushError(f"a push message is at most {MAX_PLAINTEXT} bytes")
    if len(auth_secret) != 16 or len(salt) != 16:
        raise PushError("the authentication secret and the salt are 16 bytes each")
    browser = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    as_public = point_bytes(server.public_key())
    shared = server.exchange(ec.ECDH(), browser)
    ikm = _hkdf(auth_secret, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    record = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)  # 0x02: the last record
    header = salt + RECORD_SIZE.to_bytes(4, "big") + bytes([len(as_public)]) + as_public
    return header + record


def audience(endpoint: str) -> str:
    parts = urlsplit(endpoint)
    return f"{parts.scheme}://{parts.netloc}"


def vapid_header(endpoint: str, keys: VapidKeys, subject: str, now_s: int) -> str:
    """The Authorization header (RFC 8292): a token for the push service's
    origin, valid `TOKEN_S`, naming the firm's contact."""
    claims = {"aud": audience(endpoint), "exp": now_s + TOKEN_S, "sub": subject}
    token = jwt.encode(claims, keys.private, algorithm="ES256", headers={"typ": "JWT"})
    return f"vapid t={token}, k={keys.public_key}"


def subject_from(public_url: str | None) -> str | None:
    """The VAPID contact: the portal's own HTTPS address (Apple's service
    refuses a token without one). None: push cannot run."""
    if not public_url:
        return None
    parts = urlsplit(public_url)
    if parts.scheme != "https" or not parts.hostname:
        return None
    return f"https://{parts.netloc}"


@dataclass(frozen=True, slots=True)
class Subscription:
    """One browser's push address and keys, as the browser gave them."""

    endpoint: str
    p256dh: str  # base64url: the browser's P-256 public key
    auth: str  # base64url: 16 bytes

    def check(self) -> None:
        if not endpoint_allowed(self.endpoint):
            raise PushError("not a push service address")
        public_point(self.p256dh)
        if len(b64u_decode(self.auth)) != 16:
            raise PushError("the authentication secret is 16 bytes")


def message(title: str, body: str, path: str) -> bytes:
    """What the portal's service worker shows: a title, a line and the page
    a tap opens (a path on the portal, never another site)."""
    if not path.startswith("/") or path.startswith("//"):
        raise PushError("a push message opens a portal page")
    data = json.dumps({"title": title, "body": body, "path": path}, sort_keys=True)
    return data.encode()


@dataclass(frozen=True, slots=True)
class Request:
    """One HTTP request to a push service, ready to send."""

    endpoint: str
    headers: Mapping[str, str]
    body: bytes


def request(
    sub: Subscription,
    plaintext: bytes,
    keys: VapidKeys,
    subject: str,
    now_s: int,
    salt: bytes,
    server: ec.EllipticCurvePrivateKey,
    urgency: str = "normal",
) -> Request:
    sub.check()
    body = encrypt(plaintext, b64u_decode(sub.p256dh), b64u_decode(sub.auth), salt, server)
    headers = {
        "Authorization": vapid_header(sub.endpoint, keys, subject, now_s),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(TTL_S),
        "Urgency": urgency,
    }
    return Request(sub.endpoint, headers, body)


def outcome(status: int) -> str:
    """`sent`, `gone` (the browser withdrew; the subscription ends) or
    `failed` (tried again later)."""
    if 200 <= status < 300:
        return "sent"
    if status in (404, 410):
        return "gone"
    return "failed"


class PushSender(Protocol):
    @property
    def name(self) -> str: ...

    async def send(self, req: Request) -> int:
        """POST the message; returns the push service's status code."""
        ...


@dataclass
class SandboxPushSender:
    """Sends nothing; keeps what it would have sent (development and tests)."""

    name: str = "sandbox"
    sent: list[Request] = field(default_factory=list)
    status: int = 201

    async def send(self, req: Request) -> int:
        self.sent.append(req)
        return self.status
