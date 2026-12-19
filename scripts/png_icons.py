"""Make the PNG app icons and the favicon from the SVG app icon (D-15.147).

    uv run --no-project --with resvg-py python scripts/png_icons.py

The SVG icon (`portal/public/brand/app-icon.svg`, the same file in the
Office) stays the source; this writes, into `portal/public` and
`backoffice/public`:

- `brand/icon-192.png`, `brand/icon-512.png`: the web app manifest's PNG
  icons (browsers that take no SVG icon, Android's home screen);
- `apple-touch-icon.png`, at the root: 180 x 180 on the icon's dark colour,
  with no transparent corners (an Apple phone shows them black and rounds
  the corners itself). Phones fetch it from the root unasked, so the pages
  need no link to it (and the portal's design clearance test keeps the
  vendor's name out of its pages);
- `favicon.ico`: 16, 32 and 48 pixels, for browsers and tools that ask for
  `/favicon.ico` and take no SVG.

Run it again whenever the SVG icon changes, and commit what it writes.
`tests/test_png_icons.py` checks the files and their links.
"""

import importlib
import struct
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "portal" / "public" / "brand" / "app-icon.svg"
APPS = (ROOT / "portal" / "public", ROOT / "backoffice" / "public")
# the end colour of the icon's own background gradient
APPLE_BACKGROUND = "#0B2128"
PNGS = {"icon-192.png": 192, "icon-512.png": 512}
APPLE = ("apple-touch-icon.png", 180)
ICO_SIZES = (16, 32, 48)


def ico(pngs: list[tuple[int, bytes]]) -> bytes:
    """An ICO file holding PNG images (allowed since Windows Vista)."""
    head = struct.pack("<HHH", 0, 1, len(pngs))
    offset = len(head) + 16 * len(pngs)
    entries, data = b"", b""
    for size, png in pngs:
        side = 0 if size >= 256 else size  # 0 means 256
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(png), offset)
        data += png
        offset += len(png)
    return head + entries + data


def main() -> int:
    resvg: Any = importlib.import_module("resvg_py")
    svg = SOURCE.read_text(encoding="utf-8")

    def render(size: int, background: str | None = None) -> bytes:
        return bytes(
            resvg.svg_to_bytes(svg_string=svg, width=size, height=size, background=background)
        )

    files: dict[str, bytes] = {f"brand/{n}": render(s) for n, s in PNGS.items()}
    files[APPLE[0]] = render(APPLE[1], APPLE_BACKGROUND)
    files["favicon.ico"] = ico([(s, render(s)) for s in ICO_SIZES])
    for app in APPS:
        if (app / "brand" / "app-icon.svg").read_text(encoding="utf-8") != svg:
            print(f"{app}: its app-icon.svg differs from {SOURCE}", file=sys.stderr)
            return 1
        for name, data in files.items():
            (app / name).write_bytes(data)
            print(f"wrote {(app / name).relative_to(ROOT)} ({len(data)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
