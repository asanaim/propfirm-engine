"""What a crawler reads in a page without running its scripts (M2).

A stdlib `HTMLParser` (no third party parser, nothing executed) collects
the title, meta robots and description, the canonical link, the H1s, the
links, the JSON-LD blocks and the visible text, which excludes scripts,
styles and templates. The `X-Robots-Tag` header is read by the caller.
"""

from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Final

_HIDDEN: Final = frozenset({"script", "style", "template"})
_VOID: Final = frozenset({"meta", "link", "br", "img", "input", "hr", "source", "wbr"})


@dataclass(slots=True)
class PageRead:
    title: str | None = None
    description: str | None = None
    robots: str = ""
    canonical: str | None = None
    h1: int = 0
    links: list[str] = field(default_factory=list)
    json_ld: list[str] = field(default_factory=list)
    text: str = ""


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out = PageRead()
        self._stack: list[str] = []
        self._title: list[str] | None = None
        self._ld: list[str] | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "title" and self.out.title is None:
            self._title = []
        elif tag == "meta":
            name = a.get("name", "").lower()
            if name == "robots":
                self.out.robots = (self.out.robots + "," + a.get("content", "")).strip(",")
            elif name == "description" and self.out.description is None:
                self.out.description = a.get("content", "").strip()
        elif tag == "link" and "canonical" in a.get("rel", "").lower().split():
            if self.out.canonical is None:
                self.out.canonical = a.get("href", "").strip()
        elif tag == "h1":
            self.out.h1 += 1
        elif tag == "a" and a.get("href"):
            self.out.links.append(a["href"].strip())
        elif tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self._ld = []
        if tag not in _VOID:
            self._stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag == "title" and self._title is not None:
            self.out.title = " ".join("".join(self._title).split())
            self._title = None
        elif tag == "script" and self._ld is not None:
            self.out.json_ld.append("".join(self._ld))
            self._ld = None
        if tag in self._stack:
            while self._stack and self._stack.pop() != tag:
                pass

    def handle_data(self, data: str) -> None:
        if self._title is not None:
            self._title.append(data)
        if self._ld is not None:
            self._ld.append(data)
        if not any(t in _HIDDEN for t in self._stack) and self._title is None:
            self._text.append(data)

    def finish(self) -> PageRead:
        self.close()
        self.out.text = " ".join(" ".join(self._text).split())
        return self.out


def read_page(body: str) -> PageRead:
    reader = _Reader()
    reader.feed(body)
    return reader.finish()
