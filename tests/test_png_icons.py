"""PNG app icons and the favicon (D-15.147): browsers that take no SVG icon
and Apple home screens get PNG copies of the SVG app icon, made by
`scripts/png_icons.py`, in the portal and the Office alike."""

import hashlib
import json
import struct
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APPS = (ROOT / "portal", ROOT / "backoffice")
# the SVG the PNGs were made from; a new icon needs scripts/png_icons.py again
SOURCE_SHA256 = (
    "cd6db4b7a66ca7d2e4679bb3c236b399fae350664851f545d356a6f1b2b63bb8"  # pragma: allowlist secret
)
PNGS = {"brand/icon-192.png": 192, "brand/icon-512.png": 512, "apple-touch-icon.png": 180}


def png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    assert data[12:16] == b"IHDR"
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def top_left_alpha(data: bytes) -> int:
    """The first pixel's alpha (8 bit RGBA): every PNG row filter leaves the
    first pixel of the first row as it is."""
    assert data[24:26] == b"\x08\x06", "expected 8 bit RGBA"
    pos, idat = 8, b""
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        kind = data[pos + 4 : pos + 8]
        if kind == b"IDAT":
            idat += data[pos + 8 : pos + 8 + length]
        pos += 12 + length
    raw = zlib.decompress(idat)
    return raw[1 + 3]  # filter byte, then R, G, B, A


def test_the_pngs_come_from_the_current_svg_icon() -> None:
    svgs = {(app / "public/brand/app-icon.svg").read_bytes() for app in APPS}
    assert len(svgs) == 1, "the portal and the Office have different SVG icons"
    digest = hashlib.sha256(svgs.pop()).hexdigest()
    assert digest == SOURCE_SHA256, "the SVG icon changed: run scripts/png_icons.py"


@pytest.mark.parametrize("app", APPS, ids=lambda a: a.name)
def test_each_png_has_its_size(app: Path) -> None:
    for name, side in PNGS.items():
        assert png_size((app / "public" / name).read_bytes()) == (side, side), name


def test_the_apple_icon_has_no_transparent_corner() -> None:
    """An Apple phone shows transparency as black and rounds corners itself."""
    for app in APPS:
        assert top_left_alpha((app / "public/apple-touch-icon.png").read_bytes()) == 255
    # the manifest icons keep the SVG's rounded, transparent corners
    assert top_left_alpha((APPS[0] / "public/brand/icon-512.png").read_bytes()) == 0


@pytest.mark.parametrize("app", APPS, ids=lambda a: a.name)
def test_the_favicon_holds_16_32_and_48_pixel_pngs(app: Path) -> None:
    data = (app / "public/favicon.ico").read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1)
    sides = []
    for i in range(count):
        w, h, _, _, _, _, length, offset = struct.unpack(
            "<BBBBHHII", data[6 + 16 * i : 22 + 16 * i]
        )
        assert png_size(data[offset : offset + length]) == (w, h)
        sides.append(w)
    assert sides == [16, 32, 48]


def test_both_apps_ship_the_same_files() -> None:
    for name in (*PNGS, "favicon.ico"):
        portal, office = ((app / "public" / name).read_bytes() for app in APPS)
        assert portal == office, name


@pytest.mark.parametrize("app", APPS, ids=lambda a: a.name)
def test_the_manifest_and_the_page_link_them(app: Path) -> None:
    manifest = json.loads((app / "public/manifest.webmanifest").read_text(encoding="utf-8"))
    icons = {(i["src"], i["sizes"], i["type"]) for i in manifest["icons"]}
    assert icons == {
        ("/brand/app-icon.svg", "any", "image/svg+xml"),
        ("/brand/icon-192.png", "192x192", "image/png"),
        ("/brand/icon-512.png", "512x512", "image/png"),
    }
    for i in manifest["icons"]:
        assert (app / "public" / i["src"].lstrip("/")).is_file()
    page = (app / "index.html").read_text(encoding="utf-8")
    assert '<link rel="icon" href="/favicon.ico" sizes="48x48" />' in page
    assert '<link rel="icon" type="image/svg+xml" href="/brand/app-icon.svg" />' in page
    # the touch icon is fetched from the root unasked; the portal's pages
    # carry no vendor name (portal/src/styles/clearance.test.ts)
    assert "apple" not in page.lower()
