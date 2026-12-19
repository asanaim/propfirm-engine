"""Anchors in write-once object storage (D-15.100; the architecture's open
decision on where production anchors live).

The file store keeps anchors on the database's own server, so whoever can
rewrite the database there can usually rewrite the file too. This store
puts each anchor in an S3-compatible bucket with Object Lock in compliance
mode (Backblaze B2 in production): once written, no one, the account owner
included, can change or delete that object version until its retention
ends. The application key used should also lack the delete capability.

Each anchor is one object whose name carries it:
`<prefix>/<journal>/<seq, 12 digits>-<hash>`, so one listing reads them all
without a request per anchor. Listing goes through object *versions*, never
the plain listing: in a versioned bucket a delete marker hides a key from
the plain listing while the locked version stays, and an anchor hidden that
way would let a rollback pass. Two hashes for one record, from any source,
is `AnchorCorrupt`.

`MirroredAnchorStore` writes the local file first (fast, and the backups
copy it), then the bucket one anchor behind (so an offsite restore never
lacks a record the bucket names); it reads both and requires them to agree. With
the bucket unreadable, reading raises `AnchorError`: the engine does not
start on anchors it cannot check (fail closed), while publishing stays not
fail-stop (the runner keeps the anchor and retries; `propfirm.journal.runner`).

Requests are signed with AWS Signature Version 4 (`sign`), checked against
AWS's published examples in the tests.
"""

import base64
import hashlib
import hmac
import re
import urllib.parse
import xml.etree.ElementTree as ET  # nosec B405: the bucket's own replies, over TLS
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

import httpx

from propfirm.journal.anchor import Anchor, AnchorCorrupt, AnchorError, AnchorStore

SERVICE: Final = "s3"
EMPTY_SHA256: Final = hashlib.sha256(b"").hexdigest()
RETAIN_DAYS: Final = 2190  # six years: the records' five plus one [DEFAULT]
_NAME = re.compile(r"(?P<seq>[0-9]{12})-(?P<hash>[0-9a-f]{64})")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"


def _quote(text: str, safe: str) -> str:
    return urllib.parse.quote(text, safe=safe)


def sign(
    method: str,
    url: str,
    headers: Mapping[str, str],
    payload_sha256: str,
    *,
    key_id: str,
    secret: str,
    region: str,
    when: datetime,
    service: str = SERVICE,
) -> dict[str, str]:
    """The headers to send: `headers` plus x-amz-date, x-amz-content-sha256
    and Authorization (Signature Version 4, every header signed). The URL's
    path must already be in its sent (percent-encoded) form."""
    parts = urllib.parse.urlsplit(url)
    stamp = when.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    day = stamp[:8]
    out = {k.lower(): v.strip() for k, v in headers.items()}
    out["host"] = parts.netloc
    out["x-amz-date"] = stamp
    out["x-amz-content-sha256"] = payload_sha256
    query = sorted(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
    canonical_query = "&".join(f"{_quote(k, '-_.~')}={_quote(v, '-_.~')}" for k, v in query)
    names = sorted(out)
    canonical = "\n".join(
        [
            method,
            parts.path or "/",
            canonical_query,
            "".join(f"{n}:{out[n]}\n" for n in names),
            ";".join(names),
            payload_sha256,
        ]
    )
    scope = f"{day}/{region}/{service}/aws4_request"
    to_sign = "\n".join(
        ["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(canonical.encode()).hexdigest()]
    )
    k = hmac.new(f"AWS4{secret}".encode(), day.encode(), hashlib.sha256).digest()
    for part in (region, service, "aws4_request"):
        k = hmac.new(k, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    out["authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={key_id}/{scope}, "
        f"SignedHeaders={';'.join(names)}, Signature={signature}"
    )
    return out


@dataclass(frozen=True, slots=True)
class Bucket:
    endpoint: str  # https://s3.<region>.backblazeb2.com
    region: str
    name: str
    key_id: str
    secret: str

    def url(self, key: str = "", query: str = "") -> str:
        path = "/" + _quote(self.name, "") + ("/" + _quote(key, "/-_.~") if key else "")
        return self.endpoint.rstrip("/") + path + (f"?{query}" if query else "")


class ObjectLockAnchorStore:
    """Anchors as compliance-locked objects (see the module's text)."""

    def __init__(
        self,
        bucket: Bucket,
        prefix: str,
        *,
        retain_days: int = RETAIN_DAYS,
        client: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if not re.fullmatch(r"[a-z0-9-]{1,40}", prefix):
            raise ValueError("prefix: 1 to 40 of a-z, 0-9 and -")
        if retain_days < 1:
            raise ValueError("retain_days must be at least 1")
        self._bucket = bucket
        self._prefix = prefix
        self._retain = timedelta(days=retain_days)
        self._client = client or httpx.AsyncClient(timeout=20)
        self._clock = clock  # measures retention only; no decision reads it

    def _key(self, anchor: Anchor) -> str:
        return f"{self._prefix}/{anchor.journal}/{anchor.seq:012d}-{anchor.hash}"

    async def _send(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes = b""
    ) -> httpx.Response:
        signed = sign(
            method,
            url,
            headers,
            hashlib.sha256(body).hexdigest(),
            key_id=self._bucket.key_id,
            secret=self._bucket.secret,
            region=self._bucket.region,
            when=self._clock(),
        )
        try:
            return await self._client.request(method, url, headers=signed, content=body)
        except httpx.HTTPError as exc:
            raise AnchorError(f"anchor bucket unreachable: {exc!r}") from exc

    async def publish(self, anchor: Anchor) -> None:
        body = f'{{"hash":"{anchor.hash}","journal":"{anchor.journal}","seq":{anchor.seq}}}\n'
        data = body.encode("ascii")
        until = (self._clock() + self._retain).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        headers = {
            "content-type": "application/json",
            "content-md5": base64.b64encode(
                hashlib.md5(data, usedforsecurity=False).digest()
            ).decode(),
            "x-amz-object-lock-mode": "COMPLIANCE",
            "x-amz-object-lock-retain-until-date": until,
        }
        response = await self._send("PUT", self._bucket.url(self._key(anchor)), headers, data)
        if response.status_code != 200:
            raise AnchorError(
                f"anchor not stored: HTTP {response.status_code} {response.text[:200]}"
            )

    async def anchors(self, journal: str) -> list[Anchor]:
        prefix = f"{self._prefix}/{journal}/"
        found: dict[int, Anchor] = {}
        for key in await self._keys(prefix):
            match = _NAME.fullmatch(key[len(prefix) :]) if key.startswith(prefix) else None
            if match is None:
                raise AnchorCorrupt(f"anchor bucket holds an unknown object: {key[:120]}")
            anchor = Anchor(journal, int(match["seq"]), match["hash"])
            if found.setdefault(anchor.seq, anchor) != anchor:
                raise AnchorCorrupt(f"bucket: two hashes for record {anchor.seq}")
        return [found[seq] for seq in sorted(found)]

    async def journals(self) -> set[str]:
        """Every journal with an anchor under this prefix (audit M8)."""
        prefix = f"{self._prefix}/"
        found: set[str] = set()
        for key in await self._keys(prefix):
            journal, _, name = key[len(prefix) :].partition("/")
            if not (_HEX64.fullmatch(journal) and _NAME.fullmatch(name)):
                raise AnchorCorrupt(f"anchor bucket holds an unknown object: {key[:120]}")
            found.add(journal)
        return found

    async def _keys(self, prefix: str) -> list[str]:
        """The key of every object version under `prefix`, all pages."""
        keys: list[str] = []
        marker: dict[str, str] = {}
        while True:
            query = urllib.parse.urlencode(
                {"versions": "", "prefix": prefix, "max-keys": "1000", **marker},
                quote_via=urllib.parse.quote,
            )
            response = await self._send("GET", self._bucket.url(query=query), {})
            if response.status_code != 200:
                raise AnchorError(f"anchors not listed: HTTP {response.status_code}")
            try:
                root = ET.fromstring(response.content)  # nosec B314: see the import
            except ET.ParseError as exc:
                raise AnchorError("anchor listing unreadable") from exc
            for version in root.iter(f"{_NS}Version"):  # delete markers are not versions
                keys.append(version.findtext(f"{_NS}Key") or "")
            if root.findtext(f"{_NS}IsTruncated") != "true":
                return keys
            marker = {
                "key-marker": root.findtext(f"{_NS}NextKeyMarker") or "",
                "version-id-marker": root.findtext(f"{_NS}NextVersionIdMarker") or "",
            }

    async def check(self) -> str:
        """Prove the bucket keeps what is written: put a test object locked
        for a day, find its version, try to delete that version. A delete
        that succeeds means the bucket is not write-once: AnchorError."""
        name = f"{self._prefix}-check/{self._clock().strftime('%Y%m%dT%H%M%S%fZ')}"
        data = b"anchor store check\n"
        until = (self._clock() + timedelta(days=1)).astimezone(UTC)
        headers = {
            "content-type": "text/plain",
            "content-md5": base64.b64encode(
                hashlib.md5(data, usedforsecurity=False).digest()
            ).decode(),
            "x-amz-object-lock-mode": "COMPLIANCE",
            "x-amz-object-lock-retain-until-date": until.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        put = await self._send("PUT", self._bucket.url(name), headers, data)
        if put.status_code != 200:
            detail = put.text[:200]
            raise AnchorError(f"check: cannot write: HTTP {put.status_code} {detail}")
        version = put.headers.get("x-amz-version-id")
        if not version:
            raise AnchorError("check: no version id: the bucket is not versioned (Object Lock off)")
        query = urllib.parse.urlencode({"versionId": version}, quote_via=urllib.parse.quote)
        gone = await self._send("DELETE", self._bucket.url(name, query), {})
        if 200 <= gone.status_code < 300:
            raise AnchorError("check: a locked version was deleted: the bucket is not write-once")
        refused = gone.status_code
        return f"ok: {self._bucket.name} keeps locked objects (delete refused, HTTP {refused})"


class MirroredAnchorStore:
    """The local file first, then the bucket one anchor behind; reads both,
    which must agree.

    One behind: an anchor names a checkpoint just committed, and the WAL
    holding that commit reaches the offsite backup up to a minute later
    (D-15.99). A server lost inside that minute would come back from the
    backup without the anchored record, and the engine would refuse it as
    rolled back. The bucket therefore gets each anchor when the next one is
    written (checkpoints come every 10 minutes); the newest stays in the
    file and in memory. A process restart drops the held one; the next
    checkpoint's anchor covers it."""

    def __init__(self, local: AnchorStore, remote: AnchorStore) -> None:
        self._local = local
        self._remote = remote
        self._pending: list[Anchor] = []  # not yet in the bucket, oldest first

    async def publish(self, anchor: Anchor) -> None:
        await self._local.publish(anchor)
        if anchor not in self._pending:
            self._pending.append(anchor)
        while len(self._pending) > 1:  # all but the newest; a failure keeps them
            await self._remote.publish(self._pending[0])
            self._pending.pop(0)

    async def anchors(self, journal: str) -> list[Anchor]:
        found = {a.seq: a for a in await self._remote.anchors(journal)}
        for anchor in await self._local.anchors(journal):
            if found.setdefault(anchor.seq, anchor) != anchor:
                raise AnchorCorrupt(f"file and bucket differ at record {anchor.seq}")
        return [found[seq] for seq in sorted(found)]

    async def journals(self) -> set[str]:
        return await self._remote.journals() | await self._local.journals()


ENV_PREFIX: Final = "PROPFIRM_ANCHOR_S3_"


def bucket_from_env(env: Mapping[str, str]) -> Bucket | None:
    """The anchor bucket from PROPFIRM_ANCHOR_S3_{ENDPOINT,REGION,BUCKET,KEY,
    KEY_SECRET}; None when ENDPOINT is unset; an error when it is half set."""
    names = ("ENDPOINT", "REGION", "BUCKET", "KEY", "KEY_SECRET")
    values = {n: env.get(ENV_PREFIX + n, "").strip() for n in names}
    if not values["ENDPOINT"]:
        if any(values.values()):
            raise ValueError(f"{ENV_PREFIX}ENDPOINT is required with the other anchor settings")
        return None
    missing = [ENV_PREFIX + n for n, v in values.items() if not v]
    if missing:
        raise ValueError(f"anchor bucket settings missing: {', '.join(missing)}")
    if not values["ENDPOINT"].startswith("https://"):
        raise ValueError(f"{ENV_PREFIX}ENDPOINT must be https://")
    return Bucket(
        values["ENDPOINT"], values["REGION"], values["BUCKET"], values["KEY"], values["KEY_SECRET"]
    )


def anchor_store(
    env: Mapping[str, str], local: AnchorStore | None, prefix: str
) -> AnchorStore | None:
    """The store a service uses: the file, mirrored to the bucket when one is
    configured. A bucket without a file is refused: the backups copy the file."""
    bucket = bucket_from_env(env)
    if bucket is None:
        return local
    if local is None:
        raise ValueError("an anchor bucket needs the anchor file too")
    days = int(env.get(ENV_PREFIX + "RETAIN_DAYS") or RETAIN_DAYS)
    return MirroredAnchorStore(local, ObjectLockAnchorStore(bucket, prefix, retain_days=days))


def main() -> int:
    """`python -m propfirm.journal.anchor_remote --check`: the bucket from the
    environment is reachable and write-once (deploy/install.sh runs it)."""
    import asyncio
    import os
    import sys

    if sys.argv[1:] != ["--check"]:
        print("usage: python -m propfirm.journal.anchor_remote --check", file=sys.stderr)
        return 2
    try:
        bucket = bucket_from_env(os.environ)
    except ValueError as exc:
        print(f"anchor bucket: {exc}", file=sys.stderr)
        return 1
    if bucket is None:
        print("anchor bucket: not configured (the anchor file only)")
        return 0
    try:
        print(asyncio.run(ObjectLockAnchorStore(bucket, "journal").check()))
    except AnchorError as exc:
        print(f"anchor bucket: FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
