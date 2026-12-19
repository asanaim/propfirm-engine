"""Images uploaded from the console for the website (rule AC17; D-15.41).

The maintenance and registration closed pages, the SEO card, partner logos
and the brand logos each name an image by its path on the site. Until now
such a file had to be placed on the site first; staff now upload it in the
Office (Website, Images) and use the address it is given.

What is taken: PNG, JPEG or WebP, told by the file's first bytes, never by
its name; at most `IMAGE_MAX` bytes and `SIDE_MAX` pixels a side. Not SVG:
an SVG is a document that can carry script. Metadata that can locate or
name a person is removed before the file is kept: a JPEG's EXIF and XMP
(APP1), IPTC (APP13) and comments; a PNG's text, EXIF and time chunks. A
WebP that carries EXIF or XMP is refused (it would have to be rewritten).
The image itself is never decoded or re-encoded.

Where it is kept: the settings schema, table `images`, one row per distinct
content (its SHA-256 after the metadata is removed), append-only like every
other record (rule AC27). An upload of the same content again returns the
first row. No outside storage, provider or key.

Who sees it: staff who may change settings upload; staff who may read them
list and preview. The public address `/api/site/images/<sha256>.<ext>`
serves an image only while an approved setting in force names it (a
website section's image field, a partner's logo, a brand logo), so an
upload is published only through the usual proposal and a second person's
approval (rule AC00). An image no setting names any more stops being served.
"""

import base64
import binascii
import hashlib
import re
import struct
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import asyncpg

from propfirm.pgschema import check_schema

IMAGE_MAX = 2 * 1024 * 1024  # bytes, as uploaded
SIDE_MAX = 4096  # pixels, width and height
NAME_MAX = 80
KINDS = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}
PREFIX = "/api/site/images/"
ADDRESS = re.compile(r"^/api/site/images/([0-9a-f]{64})\.(png|jpg|webp)$")
FILE = re.compile(r"^([0-9a-f]{64})\.(png|jpg|webp)$")
_UNSAFE = re.compile(r"[^A-Za-z0-9._ -]+")

_PNG = b"\x89PNG\r\n\x1a\n"
# PNG chunks dropped: free text, EXIF, last change time
_PNG_DROP = frozenset({b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"})
# JPEG segments dropped: APP1 (EXIF, XMP), APP13 (IPTC), COM
_JPEG_DROP = frozenset({0xE1, 0xED, 0xFE})
# JPEG start of frame markers (they carry the size)
_SOF = frozenset({0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF})
# what may stand between two scans: Huffman, arithmetic and quantization
# tables, the restart interval, the number of lines, and the next scan
_BETWEEN_SCANS = frozenset({0xC4, 0xCC, 0xDB, 0xDD, 0xDC, 0xDA})


class ImageRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Image:
    """An image as it is kept: metadata removed, its size read."""

    name: str
    ext: str
    width: int
    height: int
    content: bytes

    @property
    def mime(self) -> str:
        return KINDS[self.ext]

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.content).hexdigest()

    @property
    def address(self) -> str:
        return address(self.sha256, self.ext)


def address(sha256: str, ext: str) -> str:
    """The image's path on the site, as a website field names it."""
    return f"{PREFIX}{sha256}.{ext}"


def _broken() -> ImageRefused:
    return ImageRefused("broken", "the image is damaged or not whole; save it again and upload")


def _png(data: bytes) -> tuple[bytes, int, int]:
    """A PNG without its text, EXIF and time chunks, and its size."""
    out = bytearray(_PNG)
    at, width, height, ended = len(_PNG), 0, 0, False
    while at < len(data):
        if at + 12 > len(data):
            raise _broken()
        length = struct.unpack(">I", data[at : at + 4])[0]
        kind = data[at + 4 : at + 8]
        end = at + 12 + length
        if end > len(data):
            raise _broken()
        if at == len(_PNG):
            if kind != b"IHDR" or length != 13:
                raise _broken()
            width, height = struct.unpack(">II", data[at + 8 : at + 16])
        if kind not in _PNG_DROP:
            out += data[at:end]
        at = end
        if kind == b"IEND":
            ended = True
            break
    if not ended:
        raise _broken()
    return bytes(out), width, height


def _jpeg(data: bytes) -> tuple[bytes, int, int]:
    """A JPEG without its EXIF, XMP, IPTC and comment segments, and its
    size (from its one start of frame). The whole file is walked: scan
    data is kept as it is; between scans only tables, restart intervals and
    the next scan are kept (metadata there is dropped too); a second frame
    header or anything after the end of the image is refused, so a second
    picture appended to the first cannot keep its EXIF (audit L35)."""
    out = bytearray(data[:2])
    at, width, height, framed, scanned = 2, 0, 0, False, False
    while True:
        while at + 1 < len(data) and data[at] == 0xFF and data[at + 1] == 0xFF:
            at += 1  # fill bytes
        if at + 2 > len(data) or data[at] != 0xFF:
            raise _broken()
        marker = data[at + 1]
        if marker == 0xD9:
            if not scanned or at + 2 != len(data):
                raise _broken()  # no image data, or something after its end
            out += data[at : at + 2]
            return bytes(out), width, height
        if 0xD0 <= marker <= 0xD8 or marker == 0x01:
            raise _broken()  # a restart outside a scan, a second start of image
        if at + 4 > len(data):
            raise _broken()
        length = struct.unpack(">H", data[at + 2 : at + 4])[0]
        end = at + 2 + length
        if length < 2 or end > len(data):
            raise _broken()
        if marker in _SOF:
            if length < 8 or framed:
                raise _broken()  # one frame header only
            framed = True
            height, width = struct.unpack(">HH", data[at + 5 : at + 9])
        elif scanned and marker not in _BETWEEN_SCANS and marker not in _JPEG_DROP:
            raise _broken()
        if marker not in _JPEG_DROP:
            out += data[at:end]
        at = end
        if marker == 0xDA:  # start of scan: its data, up to the next marker
            if not framed:
                raise _broken()
            scanned = True
            at = _scan_end(data, at)
            out += data[end:at]


def _scan_end(data: bytes, at: int) -> int:
    """Where the entropy coded data from `at` ends: the next marker that is
    not a stuffed zero, a fill byte or a restart."""
    while True:
        at = data.find(b"\xff", at)
        if at < 0 or at + 1 >= len(data):
            raise _broken()
        following = data[at + 1]
        if following == 0x00 or 0xD0 <= following <= 0xD7:
            at += 2
        elif following == 0xFF:
            at += 1
        else:
            return at


def _webp(data: bytes) -> tuple[bytes, int, int]:
    """A WebP's size; refused when it carries EXIF or XMP."""
    if len(data) < 30 or struct.unpack("<I", data[4:8])[0] + 8 != len(data):
        raise _broken()
    chunk = data[12:16]
    if chunk == b"VP8 ":
        if data[23:26] != b"\x9d\x01\x2a":
            raise _broken()
        w, h = struct.unpack("<HH", data[26:30])
        return data, w & 0x3FFF, h & 0x3FFF
    if chunk == b"VP8L":
        if data[20] != 0x2F:
            raise _broken()
        bits = int.from_bytes(data[21:25], "little")
        return data, (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8X":
        if data[20] & 0x0C:
            raise ImageRefused(
                "metadata", "the WebP carries EXIF or XMP data; save it without metadata"
            )
        w = int.from_bytes(data[24:27], "little") + 1
        h = int.from_bytes(data[27:30], "little") + 1
        return data, w, h
    raise _broken()


def check_upload(name: str, data: str) -> Image:
    """An image as sent (base64): what it is, from its first bytes; its
    metadata removed; its size checked; its name made safe and given the
    extension of what it is."""
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ImageRefused("broken", "the file did not arrive whole; upload it again") from exc
    if not raw:
        raise ImageRefused("empty", "the file is empty")
    if len(raw) > IMAGE_MAX:
        raise ImageRefused("large", "an image is at most 2 MB")
    if raw.startswith(_PNG):
        ext, (content, width, height) = "png", _png(raw)
    elif raw.startswith(b"\xff\xd8\xff"):
        ext, (content, width, height) = "jpg", _jpeg(raw)
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        ext, (content, width, height) = "webp", _webp(raw)
    else:
        raise ImageRefused("kind", "upload a PNG, JPEG or WebP image (SVG is not taken)")
    if width == 0 or height == 0:
        raise _broken()
    if not (1 <= width <= SIDE_MAX and 1 <= height <= SIDE_MAX):
        raise ImageRefused("side", f"an image is at most {SIDE_MAX} pixels wide and high")
    safe = _UNSAFE.sub("_", name).strip(" ._")
    stem = (safe.rsplit(".", 1)[0] if "." in safe else safe).strip(" ._")[:NAME_MAX]
    return Image(f"{stem or 'image'}.{ext}", ext, width, height, content)


def addresses_in_force(
    sections: Mapping[str, Any], images: Mapping[str, Iterable[str]], brand: Any
) -> frozenset[str]:
    """Every uploaded image an approved setting in force names: the image
    fields of each website section (`images`: a section's image field
    names), every partner's logo, and the brand's two logos."""
    found: set[str] = set()
    for name, section in sections.items():
        for key in images.get(name, ()):
            found.add(section.fields.get(key, ""))
        if name == "partners":
            found.update(item.get("logo", "") for item in section.items)
    if brand is not None:
        found.update((brand.logo, brand.logo_on_dark))
    return frozenset(a for a in found if ADDRESS.match(a))


def _view(row: Any) -> dict[str, Any]:
    return {
        "address": address(row["sha256"], row["ext"]),
        "sha256": row["sha256"],
        "name": row["name"],
        "mime": KINDS[row["ext"]],
        "width": row["width"],
        "height": row["height"],
        "size": row["size"],
        "uploaded_by": row["uploaded_by"],
        "uploaded_at": row["uploaded_at"],
    }


class SiteImages:
    """The uploaded images (settings schema, table `images`)."""

    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)

    async def add(self, image: Image, by: str, ts: int) -> tuple[dict[str, Any], bool]:
        """Keep an image; the same content again returns the first upload.
        True: it is new."""
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                f"INSERT INTO {self._s}.images "
                f"(sha256, ext, name, width, height, size, content, uploaded_by, uploaded_at) "
                f"VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) "
                f"ON CONFLICT (sha256) DO NOTHING "
                f"RETURNING sha256, ext, name, width, height, size, uploaded_by, uploaded_at",
                image.sha256,
                image.ext,
                image.name,
                image.width,
                image.height,
                len(image.content),
                image.content,
                by,
                ts,
            )
            if row is not None:
                return _view(row), True
            row = await conn.fetchrow(
                f"SELECT sha256, ext, name, width, height, size, uploaded_by, uploaded_at "
                f"FROM {self._s}.images WHERE sha256 = $1",
                image.sha256,
            )
        if row is None:  # pragma: no cover - the conflict says it exists
            raise ImageRefused("broken", "the image could not be kept; upload it again")
        return _view(row), False

    async def list(self, limit: int = 200) -> list[dict[str, Any]]:
        """The newest uploads first, without their content."""
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                f"SELECT sha256, ext, name, width, height, size, uploaded_by, uploaded_at "
                f"FROM {self._s}.images ORDER BY uploaded_at DESC, sha256 LIMIT $1",
                limit,
            )
        return [_view(r) for r in rows]

    async def content(self, sha256: str, ext: str) -> bytes | None:
        """An image's bytes, or None: no such upload."""
        async with self._pool.acquire() as conn:
            found: bytes | None = await conn.fetchval(
                f"SELECT content FROM {self._s}.images WHERE sha256 = $1 AND ext = $2",
                sha256,
                ext,
            )
        return None if found is None else bytes(found)
