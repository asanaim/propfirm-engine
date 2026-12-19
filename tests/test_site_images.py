"""Rule AC17 (D-15.41): images uploaded from the console for the website.

What is taken and what is removed from it; who may upload and preview; and
the public address, which serves an image only while an approved setting
in force names it."""

import asyncio
import base64
import hashlib
import struct
import zlib
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from propfirm.api.app import Deps, create_app
from propfirm.settings.images import (
    IMAGE_MAX,
    Image,
    ImageRefused,
    address,
    addresses_in_force,
    check_upload,
)
from propfirm.settings.service import Settings
from propfirm.settings.site import SiteSection
from tests.auth_rig import FakeCustomers, bearer, verifier
from tests.test_settings import (
    BASE,
    OWNERS,
    T0,
    Engine,
    MemoryAcceptances,
    MemoryProposals,
    MemoryRecords,
    TierStaff,
)

# --- test images, built byte by byte -----------------------------------------------------


def _chunk(kind: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(kind + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)


def png(width: int = 3, height: int = 2, *, text: bool = True) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    out = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
    if text:
        out += _chunk(b"tEXt", b"Author\x00Ada Trader")
        out += _chunk(b"eXIf", b"MM\x00*GPS 51.5N")
        out += _chunk(b"tIME", b"\x07\xea\x0c\x0b\x08\x00\x00")
    out += _chunk(b"IDAT", zlib.compress(b"\x00" * (width * 4 + 1) * height))
    return out + _chunk(b"IEND", b"")


def _segment(marker: int, data: bytes) -> bytes:
    return bytes([0xFF, marker]) + struct.pack(">H", len(data) + 2) + data


def jpeg(width: int = 640, height: int = 480, *, metadata: bool = True) -> bytes:
    out = b"\xff\xd8" + _segment(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00")
    if metadata:
        out += _segment(0xE1, b"Exif\x00\x00GPS 51.5N 0.1W")
        out += _segment(0xED, b"Photoshop 3.0\x00IPTC by Ada")
        out += _segment(0xFE, b"taken at home")
    sof = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    out += _segment(0xC0, sof)
    out += _segment(0xDA, b"\x03\x01\x00\x02\x11\x03\x11\x00\x3f\x00")
    return out + b"\x12\x34\x56\x78" + b"\xff\xd9"


def webp_lossless(width: int = 100, height: int = 50) -> bytes:
    bits = (width - 1) | ((height - 1) << 14)
    payload = b"\x2f" + bits.to_bytes(4, "little") + b"\x00" * 7
    body = b"WEBP" + b"VP8L" + struct.pack("<I", len(payload)) + payload
    return b"RIFF" + struct.pack("<I", len(body)) + body


def webp_extended(width: int = 100, height: int = 50, flags: int = 0) -> bytes:
    payload = bytes([flags, 0, 0, 0])
    payload += (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    body = b"WEBP" + b"VP8X" + struct.pack("<I", len(payload)) + payload + b"\x00" * 8
    return b"RIFF" + struct.pack("<I", len(body)) + body


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


# --- what is taken ----------------------------------------------------------------------


def test_a_png_keeps_its_picture_and_loses_its_text_exif_and_time() -> None:
    image = check_upload("logo.png", b64(png()))
    assert (image.ext, image.mime, image.width, image.height) == ("png", "image/png", 3, 2)
    assert png(text=False) == image.content
    for leak in (b"Ada Trader", b"GPS", b"tEXt", b"eXIf", b"tIME"):
        assert leak not in image.content
    assert image.address == f"/api/site/images/{hashlib.sha256(image.content).hexdigest()}.png"


def test_a_jpeg_keeps_its_picture_and_loses_exif_iptc_and_comments() -> None:
    image = check_upload("photo.JPEG", b64(jpeg()))
    assert (image.ext, image.mime, image.width, image.height) == ("jpg", "image/jpeg", 640, 480)
    assert image.content == jpeg(metadata=False)
    for leak in (b"GPS", b"IPTC", b"taken at home", b"Exif"):
        assert leak not in image.content
    assert image.name == "photo.jpg"


def test_a_jpeg_is_walked_to_its_end(  # audit L35
) -> None:
    # a second picture appended after the first (multi picture phone files)
    # would keep its EXIF: anything after the end of the image is refused
    for joined in (jpeg(metadata=False) + jpeg(), jpeg() + b"\x00"):
        with pytest.raises(ImageRefused) as refused:
            check_upload("two.jpg", b64(joined))
        assert refused.value.code == "broken"
    # a second frame header is refused: the size comes from one frame only
    first = jpeg(metadata=False)
    sof = struct.pack(">BHHB", 8, 1, 1, 3) + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    two_frames = first[:-2] + _segment(0xC0, sof) + first[-2:]
    with pytest.raises(ImageRefused):
        check_upload("two.jpg", b64(two_frames))
    # a progressive JPEG: tables and the next scan between scans are kept,
    # a comment or EXIF there is dropped; stuffed bytes and restarts stay
    scan = _segment(0xDA, b"\x03\x01\x00\x02\x11\x03\x11\x00\x3f\x00")
    table = _segment(0xC4, b"\x00" + b"\x00" * 16)
    data = b"\xab\xff\x00\xcd\xff\xd0\xef"
    base = first[:-6]  # up to the first scan's data
    clean = base + data + table + scan + data + b"\xff\xd9"
    dirty = base + data + _segment(0xFE, b"taken at home") + _segment(0xE1, b"Exif\x00\x00GPS")
    dirty += table + scan + data + b"\xff\xd9"
    taken = check_upload("p.jpg", b64(dirty))
    assert taken.content == clean
    assert b"GPS" not in taken.content and b"taken at home" not in taken.content
    # anything else between scans is refused
    with pytest.raises(ImageRefused):
        check_upload("p.jpg", b64(base + data + _segment(0xE0, b"JFIF") + scan + b"\xff\xd9"))


def test_a_webp_is_taken_as_it_is_and_one_with_exif_or_xmp_is_refused() -> None:
    lossless = check_upload("x.webp", b64(webp_lossless(100, 50)))
    assert (lossless.ext, lossless.width, lossless.height) == ("webp", 100, 50)
    assert lossless.content == webp_lossless(100, 50)
    extended = check_upload("x.webp", b64(webp_extended(4096, 1)))
    assert (extended.width, extended.height) == (4096, 1)
    for flag in (0x08, 0x04):  # EXIF, XMP
        with pytest.raises(ImageRefused) as refused:
            check_upload("x.webp", b64(webp_extended(flags=flag)))
        assert refused.value.code == "metadata"


def test_the_same_content_has_the_same_address_whatever_its_metadata_or_name() -> None:
    a = check_upload("a.png", b64(png()))
    b = check_upload("b.png", b64(png(text=False)))
    assert a.address == b.address and a.name != b.name


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "kind"),
        (b"GIF89a\x01\x00\x01\x00", "kind"),
        (b"<html><body>hello</body></html>", "kind"),
        (b"", "empty"),
        (png()[:-12], "broken"),  # no IEND
        (png()[:30], "broken"),
        (jpeg()[:-2], "broken"),  # no end of image
        (b"\xff\xd8\xff\xd9", "broken"),
        (webp_lossless()[:-3], "broken"),  # its RIFF size does not match
        (png(0, 2, text=False), "broken"),
        (png(4097, 1, text=False), "side"),
        (jpeg(1, 4097), "side"),
        (webp_lossless(5000, 10), "side"),
    ],
)
def test_what_is_refused(raw: bytes, code: str) -> None:
    with pytest.raises(ImageRefused) as refused:
        check_upload("x.png", b64(raw))
    assert refused.value.code == code


def test_a_file_larger_than_2_mb_or_not_base64_is_refused() -> None:
    big = png(text=False) + b"\x00" * (IMAGE_MAX)
    with pytest.raises(ImageRefused) as refused:
        check_upload("big.png", b64(big))
    assert refused.value.code == "large"
    with pytest.raises(ImageRefused) as refused:
        check_upload("x.png", "not base64!")
    assert refused.value.code == "broken"


@pytest.mark.parametrize(
    ("name", "kept"),
    [
        ("../../etc/passwd.svg", "etc_passwd.png"),
        ("<script>.png", "script.png"),
        ("logo", "logo.png"),
        ("...", "image.png"),
        ("a" * 200 + ".png", "a" * 80 + ".png"),
        ("Hero image 2026.jpg", "Hero image 2026.png"),
    ],
)
def test_a_name_is_made_safe_and_takes_the_extension_of_what_the_file_is(
    name: str, kept: str
) -> None:
    assert check_upload(name, b64(png(text=False))).name == kept


PERMISSION = {"permission": "signed letter", "permission_date": "2026-12-01"}


def test_only_uploaded_images_that_approved_settings_name_are_in_force() -> None:
    one, two, three, four = (address(c * 64, "png") for c in "abcd")
    sections = {
        "maintenance": SiteSection(
            "maintenance", {"title": "Back soon", "message": "x", "image": one}
        ),
        "partners": SiteSection(
            "partners",
            {"heading": "Partners"},
            (
                {"name": "A", "logo": two, **PERMISSION},
                {"name": "B", "logo": "/brand/b.svg", **PERMISSION},
            ),
        ),
        "registration_closed": SiteSection(
            "registration_closed", {"title": "Closed", "message": "x", "image": ""}
        ),
    }
    brand = SimpleNamespace(logo=three, logo_on_dark="/brand/logo-dark.svg")
    images = {"maintenance": ["image"], "registration_closed": ["image"], "seo": ["image"]}
    assert addresses_in_force(sections, images, brand) == {one, two, three}
    assert four not in addresses_in_force(sections, images, None)


# --- the API ------------------------------------------------------------------------------


class MemoryImages:
    def __init__(self) -> None:
        self.rows: dict[str, tuple[Image, str, int]] = {}

    def _view(self, image: Image, by: str, ts: int) -> dict[str, Any]:
        return {
            "address": image.address,
            "sha256": image.sha256,
            "name": image.name,
            "mime": image.mime,
            "width": image.width,
            "height": image.height,
            "size": len(image.content),
            "uploaded_by": by,
            "uploaded_at": ts,
        }

    async def add(self, image: Image, by: str, ts: int) -> tuple[dict[str, Any], bool]:
        new = image.sha256 not in self.rows
        self.rows.setdefault(image.sha256, (image, by, ts))
        return self._view(*self.rows[image.sha256]), new

    async def list(self, limit: int = 200) -> list[dict[str, Any]]:
        rows = sorted(self.rows.values(), key=lambda r: (-r[2], r[0].sha256))
        return [self._view(*r) for r in rows[:limit]]

    async def content(self, sha256: str, ext: str) -> bytes | None:
        found = self.rows.get(sha256)
        return found[0].content if found and found[0].ext == ext else None


class Office:
    """The API with two admins and two owners, as shipped (a second person
    approves a website change)."""

    def __init__(self, images: MemoryImages | None = None) -> None:
        self.records = MemoryRecords()
        self.proposals = MemoryProposals(self.records)
        self.images = images if images is not None else MemoryImages()
        self.now = T0

    def call(
        self,
        method: str,
        url: str,
        body: object = None,
        *,
        user: str = "admin-1",
        roles: tuple[str, ...] = ("admin",),
        signed_in: bool = True,
        images: bool = True,
    ) -> httpx.Response:
        settings = Settings(
            BASE, self.records, Engine(), proposals=self.proposals, acceptances=MemoryAcceptances()
        )
        deps = Deps(
            None,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            Engine(),
            verifier(),
            FakeCustomers(),
            policy=settings,
            settings=settings,
            clock=lambda: self.now,
            staff=TierStaff(OWNERS),  # type: ignore[arg-type]
            images=self.images if images else None,  # type: ignore[arg-type]
        )
        app = create_app(deps)
        headers = bearer(user, roles) if signed_in else {}

        async def go() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://api") as client:
                return await client.request(method, url, json=body, headers=headers)

        return asyncio.run(go())

    def upload(self, raw: bytes, name: str = "closed.png", **kw: Any) -> httpx.Response:
        return self.call("POST", "/admin/site-images", {"name": name, "data": b64(raw)}, **kw)

    def publish(self, section: str, fields: dict[str, str]) -> None:
        put = self.call("PUT", f"/admin/site/{section}", {"fields": fields, "reason": "launch"})
        assert put.status_code == 200, put.text
        pid = put.json()["proposal"]["id"]
        ok = self.call(
            "POST", f"/admin/settings/proposals/{pid}/approve", {"reason": "ok"}, user="admin-2"
        )
        assert ok.status_code == 200, ok.text


def test_an_upload_is_kept_once_and_listed_with_its_address() -> None:
    office = Office()
    first = office.upload(png())
    assert first.status_code == 201, first.text
    view = first.json()
    assert view["new"] is True and view["in_use"] is False
    assert view["address"].startswith("/api/site/images/") and view["address"].endswith(".png")
    assert (view["name"], view["mime"], view["width"], view["height"]) == (
        "closed.png",
        "image/png",
        3,
        2,
    )
    assert view["uploaded_by"] == "admin-1" and view["uploaded_at"] == T0
    again = office.upload(png(text=False), name="other.png", user="admin-2")
    assert again.json()["new"] is False and again.json()["name"] == "closed.png"
    listed = office.call("GET", "/admin/site-images").json()
    assert [i["address"] for i in listed] == [view["address"]]


def test_a_refused_upload_says_why() -> None:
    office = Office()
    svg = office.upload(b"<svg><script>alert(1)</script></svg>", name="x.svg")
    assert (svg.status_code, svg.json()["detail"]["code"]) == (422, "kind")
    assert office.upload(b"", name="x.png").status_code == 422  # too short for the body
    loose = office.call(
        "POST", "/admin/site-images", {"name": "x.png", "data": b64(png()), "extra": 1}
    )
    assert loose.status_code == 422
    assert office.images.rows == {}


@pytest.mark.parametrize("roles", [("trader",), ("staff",)])
def test_only_staff_who_may_change_settings_upload_and_who_may_read_them_list(
    roles: tuple[str, ...],
) -> None:
    office = Office()
    assert office.upload(png(), roles=roles, user="u1").status_code in (401, 403)
    assert office.call("GET", "/admin/site-images", roles=roles, user="u1").status_code in (
        401,
        403,
    )
    assert office.upload(png(), signed_in=False).status_code == 401
    assert office.images.rows == {}


def test_the_office_previews_an_upload_that_is_not_published() -> None:
    office = Office()
    view = office.upload(png()).json()
    file = view["address"].rsplit("/", 1)[1]
    preview = office.call("GET", f"/admin/site-images/{file}").json()
    assert preview["mime"] == "image/png"
    assert base64.b64decode(preview["data"]) == png(text=False)
    missing = office.call("GET", f"/admin/site-images/{'0' * 64}.png")
    assert missing.status_code == 404
    other_kind = office.call("GET", f"/admin/site-images/{file[:-4]}.jpg")
    assert other_kind.status_code == 404
    assert office.call("GET", "/admin/site-images/../secret.png").status_code in (404, 422)
    assert office.call("GET", f"/admin/site-images/{file[:-4]}.svg").status_code == 422
    anon = office.call("GET", f"/admin/site-images/{file}", signed_in=False)
    assert anon.status_code == 401


def test_the_public_address_serves_an_image_only_once_an_approved_section_names_it() -> None:
    office = Office()
    view = office.upload(png()).json()
    path = view["address"].removeprefix("/api")
    assert office.call("GET", path, signed_in=False).status_code == 404  # uploaded, not used
    put = office.call(
        "PUT",
        "/admin/site/maintenance",
        {
            "fields": {"title": "Back soon", "message": "Upgrading.", "image": view["address"]},
            "reason": "launch",
        },
    )
    assert put.status_code == 200, put.text
    assert office.call("GET", path, signed_in=False).status_code == 404  # proposed, not approved
    ok = office.call(
        "POST",
        f"/admin/settings/proposals/{put.json()['proposal']['id']}/approve",
        {"reason": "ok"},
        user="admin-2",
    )
    assert ok.status_code == 200, ok.text
    served = office.call("GET", path, signed_in=False)
    assert served.status_code == 200
    assert served.content == png(text=False)
    assert served.headers["content-type"] == "image/png"
    assert served.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in served.headers["content-security-policy"]
    assert served.headers["cache-control"] == "public, max-age=86400"
    listed = office.call("GET", "/admin/site-images").json()
    assert listed[0]["in_use"] is True
    office.publish("maintenance", {"title": "Back soon", "message": "Upgrading.", "image": ""})
    assert office.call("GET", path, signed_in=False).status_code == 404  # no longer named


def test_a_partner_logo_is_served_once_approved() -> None:
    office = Office()
    logo = office.upload(webp_lossless(), name="partner.webp").json()["address"]
    put = office.call(
        "PUT",
        "/admin/site/partners",
        {
            "fields": {"heading": "Our partners"},
            "items": [
                {
                    "name": "Acme",
                    "logo": logo,
                    "permission": "signed letter",
                    "permission_date": "2026-12-01",
                }
            ],
            "reason": "launch",
        },
    )
    assert put.status_code == 200, put.text
    ok = office.call(
        "POST",
        f"/admin/settings/proposals/{put.json()['proposal']['id']}/approve",
        {"reason": "ok"},
        user="admin-2",
    )
    assert ok.status_code == 200, ok.text
    served = office.call("GET", logo.removeprefix("/api"), signed_in=False)
    assert (served.status_code, served.headers["content-type"]) == (200, "image/webp")


def test_without_the_image_store_uploads_answer_503_and_nothing_is_served() -> None:
    office = Office()
    assert office.upload(png(), images=False).status_code == 503
    assert office.call("GET", "/admin/site-images", images=False).status_code == 503
    file = f"{'a' * 64}.png"
    assert (
        office.call("GET", f"/site/images/{file}", signed_in=False, images=False).status_code == 404
    )
