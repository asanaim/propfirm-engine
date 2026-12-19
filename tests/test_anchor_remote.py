"""Anchors in write-once object storage (D-15.100): requests signed as AWS
publishes, objects locked in compliance mode, versions listed so a delete
marker cannot hide an anchor, file and bucket required to agree."""

import asyncio
import base64
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from propfirm.journal.anchor import Anchor, AnchorCorrupt, AnchorError, FileAnchorStore
from propfirm.journal.anchor_remote import (
    Bucket,
    MirroredAnchorStore,
    ObjectLockAnchorStore,
    anchor_store,
    bucket_from_env,
    sign,
)

KEY_ID = "AKIAIOSFODNN7EXAMPLE"
SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"  # pragma: allowlist secret (AWS's example)
MAY_24 = datetime(2013, 5, 24, tzinfo=UTC)
# the signatures in AWS's published S3 examples
# pragma: allowlist nextline secret
AWS_GET = (
    "f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"  # pragma: allowlist secret
)
# pragma: allowlist nextline secret
AWS_PUT = (
    "98ad721746da40c64f1a55b78f14c238d841ea1380cd77a1b5971af0ece108bd"  # pragma: allowlist secret
)
# pragma: allowlist nextline secret
AWS_LISTING = (
    "34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7"  # pragma: allowlist secret
)


def _signature(headers: dict[str, str]) -> str:
    return headers["authorization"].rsplit("Signature=", 1)[1]


def test_signatures_match_the_published_s3_examples() -> None:
    """Amazon S3's Signature Version 4 examples (GET object with a range,
    PUT object, GET with a query): the same signatures."""
    get = sign(
        "GET",
        "https://examplebucket.s3.amazonaws.com/test.txt",
        {"Range": "bytes=0-9"},
        hashlib.sha256(b"").hexdigest(),
        key_id=KEY_ID,
        secret=SECRET,
        region="us-east-1",
        when=MAY_24,
    )
    assert _signature(get) == AWS_GET
    assert "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date," in get["authorization"]
    body = b"Welcome to Amazon S3."
    put = sign(
        "PUT",
        "https://examplebucket.s3.amazonaws.com/test%24file.text",
        {"Date": "Fri, 24 May 2013 00:00:00 GMT", "x-amz-storage-class": "REDUCED_REDUNDANCY"},
        hashlib.sha256(body).hexdigest(),
        key_id=KEY_ID,
        secret=SECRET,
        region="us-east-1",
        when=MAY_24,
    )
    assert _signature(put) == AWS_PUT
    listing = sign(
        "GET",
        "https://examplebucket.s3.amazonaws.com/?max-keys=2&prefix=J",
        {},
        hashlib.sha256(b"").hexdigest(),
        key_id=KEY_ID,
        secret=SECRET,
        region="us-east-1",
        when=MAY_24,
    )
    assert _signature(listing) == AWS_LISTING


J = "a" * 64
A1, A2 = Anchor(J, 7, "b" * 64), Anchor(J, 9, "c" * 64)
BUCKET = Bucket("https://s3.us-west-004.backblazeb2.com", "us-west-004", "anchors", "k", "s")
NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)


class FakeBucket:
    """An Object Lock bucket as S3 answers it: versions kept, delete markers
    hide keys from the plain listing only."""

    def __init__(self) -> None:
        self.versions: list[tuple[str, dict[str, str], bytes]] = []
        self.hidden: set[str] = set()
        self.fail = False
        self.unlocked = False
        self.deletes: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.fail:
            raise httpx.ConnectError("down")
        assert request.headers["authorization"].startswith("AWS4-HMAC-SHA256 Credential=k/")
        path = request.url.path
        if request.method == "DELETE":
            self.deletes.append(str(request.url))
            return httpx.Response(204 if self.unlocked else 403)
        if request.method == "PUT":
            key = path.removeprefix("/anchors/")
            body = request.content
            md5 = base64.b64encode(hashlib.md5(body, usedforsecurity=False).digest()).decode()
            assert request.headers["content-md5"] == md5
            self.versions.append((key, dict(request.headers), body))
            return httpx.Response(200, headers={"x-amz-version-id": f"v{len(self.versions)}"})
        assert request.method == "GET" and path == "/anchors"
        params = request.url.params
        assert "versions" in params
        keys = [k for k, _, _ in self.versions if k.startswith(params["prefix"])]
        items = "".join(
            f"<Version><Key>{k}</Key><VersionId>v{i}</VersionId></Version>"
            for i, k in enumerate(keys)
        )
        markers = "".join(f"<DeleteMarker><Key>{k}</Key></DeleteMarker>" for k in self.hidden)
        xml = (
            '<ListVersionsResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
            f"<IsTruncated>false</IsTruncated>{items}{markers}</ListVersionsResult>"
        )
        return httpx.Response(200, content=xml.encode())


def store(fake: FakeBucket) -> ObjectLockAnchorStore:
    client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    return ObjectLockAnchorStore(BUCKET, "journal", client=client, clock=lambda: NOW)


def test_each_anchor_is_a_compliance_locked_object_named_by_itself() -> None:
    fake = FakeBucket()

    async def run() -> list[Anchor]:
        s = store(fake)
        await s.publish(A1)
        await s.publish(A2)
        await s.publish(A1)  # a retry: a second version of the same anchor
        return await s.anchors(J)

    assert asyncio.run(run()) == [A1, A2]
    key, headers, body = fake.versions[0]
    assert key == f"journal/{J}/000000000007-{'b' * 64}"
    assert headers["x-amz-object-lock-mode"] == "COMPLIANCE"
    assert headers["x-amz-object-lock-retain-until-date"] == "2032-12-13T12:00:00Z"  # 2190 days
    assert json.loads(body) == {"journal": J, "seq": 7, "hash": "b" * 64}


def test_a_delete_marker_does_not_hide_an_anchor() -> None:
    fake = FakeBucket()

    async def run() -> list[Anchor]:
        s = store(fake)
        await s.publish(A2)
        fake.hidden.add(f"journal/{J}/000000000009-{'c' * 64}")
        return await s.anchors(J)

    assert asyncio.run(run()) == [A2]


def test_a_second_hash_for_a_record_or_a_foreign_object_is_tampering() -> None:
    fake = FakeBucket()

    async def run() -> None:
        s = store(fake)
        await s.publish(A1)
        await s.publish(Anchor(J, 7, "d" * 64))
        await s.anchors(J)

    with pytest.raises(AnchorCorrupt, match="two hashes for record 7"):
        asyncio.run(run())
    fake = FakeBucket()
    fake.versions.append((f"journal/{J}/notes.txt", {}, b""))
    with pytest.raises(AnchorCorrupt, match="unknown object"):
        asyncio.run(store(fake).anchors(J))


def test_an_unreachable_bucket_is_an_outage_not_tampering() -> None:
    fake = FakeBucket()
    fake.fail = True
    with pytest.raises(AnchorError) as caught:
        asyncio.run(store(fake).anchors(J))
    assert not isinstance(caught.value, AnchorCorrupt)


def test_the_mirror_needs_file_and_bucket_to_agree(tmp_path: Path) -> None:
    fake = FakeBucket()
    local = FileAnchorStore(tmp_path / "anchors.jsonl")

    async def run() -> list[Anchor]:
        mirror = MirroredAnchorStore(local, store(fake))
        await local.publish(Anchor(J, 3, "f" * 64))  # written before the bucket was set up
        await mirror.publish(A1)
        assert fake.versions == []  # one behind: the newest stays local
        await mirror.publish(A2)
        assert [k.rsplit("/", 1)[1][:12] for k, _, _ in fake.versions] == ["000000000007"]
        return await mirror.anchors(J)

    assert [a.seq for a in asyncio.run(run())] == [3, 7, 9]
    fake.versions.append((f"journal/{J}/000000000009-{'e' * 64}", {}, b""))
    with pytest.raises(AnchorCorrupt, match="file and bucket differ at record 9"):
        asyncio.run(MirroredAnchorStore(local, store(fake)).anchors(J))


def test_settings_are_all_or_nothing_and_need_the_file(tmp_path: Path) -> None:
    full = {
        "PROPFIRM_ANCHOR_S3_ENDPOINT": "https://s3.us-west-004.backblazeb2.com",
        "PROPFIRM_ANCHOR_S3_REGION": "us-west-004",
        "PROPFIRM_ANCHOR_S3_BUCKET": "pipridge-anchors",
        "PROPFIRM_ANCHOR_S3_KEY": "key",
        "PROPFIRM_ANCHOR_S3_KEY_SECRET": "secret",  # pragma: allowlist secret
    }
    assert bucket_from_env({}) is None
    assert bucket_from_env(full) == Bucket(
        "https://s3.us-west-004.backblazeb2.com", "us-west-004", "pipridge-anchors", "key", "secret"
    )
    with pytest.raises(ValueError, match="KEY_SECRET"):
        bucket_from_env({**full, "PROPFIRM_ANCHOR_S3_KEY_SECRET": ""})
    with pytest.raises(ValueError, match="ENDPOINT is required"):
        bucket_from_env({"PROPFIRM_ANCHOR_S3_BUCKET": "x"})
    with pytest.raises(ValueError, match="https"):
        bucket_from_env({**full, "PROPFIRM_ANCHOR_S3_ENDPOINT": "http://x"})
    local = FileAnchorStore(tmp_path / "a")
    assert anchor_store({}, local, "journal") is local
    assert isinstance(anchor_store(full, local, "journal"), MirroredAnchorStore)
    with pytest.raises(ValueError, match="needs the anchor file"):
        anchor_store(full, None, "journal")


def test_the_bucket_lags_one_anchor_and_a_failure_keeps_it(tmp_path: Path) -> None:
    """D-15.100: the bucket never names a record the offsite backup may not
    hold yet; an outage keeps the anchors for the next publish."""
    fake = FakeBucket()
    local = FileAnchorStore(tmp_path / "anchors.jsonl")
    a3 = Anchor(J, 11, "1" * 64)

    async def run() -> None:
        mirror = MirroredAnchorStore(local, store(fake))
        await mirror.publish(A1)
        fake.fail = True
        with pytest.raises(AnchorError):
            await mirror.publish(A2)  # A1 not sent
        fake.fail = False
        await mirror.publish(a3)  # A1 and A2 sent now; a3 held
        assert [a.seq for a in await store(fake).anchors(J)] == [7, 9]
        assert [a.seq for a in await local.anchors(J)] == [7, 9, 11]

    asyncio.run(run())


def test_the_check_proves_the_bucket_is_write_once() -> None:
    fake = FakeBucket()
    assert asyncio.run(store(fake).check()).startswith("ok: anchors keeps locked objects")
    key, headers, _ = fake.versions[0]
    assert key.startswith("journal-check/") and headers["x-amz-object-lock-mode"] == "COMPLIANCE"
    assert fake.deletes[0].endswith("?versionId=v1")
    fake.unlocked = True
    with pytest.raises(AnchorError, match="not write-once"):
        asyncio.run(store(fake).check())


def test_the_command_line_check(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from propfirm.journal import anchor_remote

    monkeypatch.setattr("sys.argv", ["x", "--check"])
    for name in list(__import__("os").environ):
        if name.startswith("PROPFIRM_ANCHOR_S3_"):
            monkeypatch.delenv(name)
    assert anchor_remote.main() == 0
    assert "not configured" in capsys.readouterr().out
    monkeypatch.setenv("PROPFIRM_ANCHOR_S3_BUCKET", "x")
    assert anchor_remote.main() == 1
    monkeypatch.setattr("sys.argv", ["x"])
    assert anchor_remote.main() == 2


def test_the_bucket_and_the_mirror_list_their_journals(tmp_path: Path) -> None:
    """What the start-up check needs to refuse a journal with no anchors of
    its own (audit M8, D-15.129)."""
    fake = FakeBucket()
    other = "9" * 64
    local = FileAnchorStore(tmp_path / "anchors.jsonl")

    async def run() -> tuple[set[str], set[str]]:
        s = store(fake)
        await s.publish(A1)
        await local.publish(Anchor(other, 1, "f" * 64))
        return await s.journals(), await MirroredAnchorStore(local, s).journals()

    assert asyncio.run(run()) == ({J}, {J, other})
    fake.versions.append(("journal/notes.txt", {}, b""))
    with pytest.raises(AnchorCorrupt, match="unknown object"):
        asyncio.run(store(fake).journals())
