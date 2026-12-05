"""Language manager (rule AC18, D-15.23).

The portal is written in English, the default language, which is always on
and cannot be changed here. Each further language is a setting: its code,
its name for staff, its name as its speakers write it (shown on the
picker), its writing direction, whether traders may choose it, and its
translations. An admin or owner adds or changes one, a second approves
(rule AC00); a language is switched off, never deleted (rule AC27).

A translation is keyed by the English text itself, as the portal shows it
(the "keyword" of the brief): the portal looks a text up and shows the
English when there is none, so a missing translation is never a blank. The
keys the portal uses are listed in `language_keys.json`, generated from the
portal's source by `scripts/i18n_keys.py` (a test fails when it is stale);
a proposal may translate only those.

What a translation may not change, because traders act on it:
- placeholders: `{name}` in the English must appear, once each, in the
  translation, and no other (the figures and names filled in later);
- figures: the numbers written in the English must be the same numbers in
  the translation, in any script's digits (rule AC08: figures are never
  typed as free text);
- markup: no `<` or `>`; the portal shows text, never HTML.
"""

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Any

from propfirm.policy import PolicyError

LANGUAGE = "language"
DEFAULT = "en"  # English: built in, always on, the keys themselves
# a language, optionally with its region or script: "bn", "pt-BR", "zh-Hant"
CODE = re.compile(r"[a-z]{2,3}(-[A-Z]{2}|-[A-Z][a-z]{3})?")
DIRECTIONS = ("ltr", "rtl")
PLACEHOLDER = re.compile(r"\{([a-z_][a-z0-9_]*)\}")
DIGITS = re.compile(r"\d+")  # any script's decimal digits
MAX_NAME = 40
MAX_TEXT = 1_000
MAX_TEXTS = 5_000


@cache
def keys() -> frozenset[str]:
    """The English texts the portal translates (`language_keys.json`)."""
    raw = resources.files("propfirm.settings").joinpath("language_keys.json").read_text("utf-8")
    found = json.loads(raw)
    return frozenset(found["keys"])


def _numbers(text: str) -> list[int]:
    """The numbers written in a text outside its placeholders, as values,
    in order of size: "৫০" and "50" are the same number."""
    return sorted(int(d) for d in DIGITS.findall(PLACEHOLDER.sub(" ", text)))


def check_text(key: str, text: str) -> None:
    """Refuse a translation that changes what a trader acts on."""
    if not isinstance(key, str) or not key or key != key.strip() or len(key) > MAX_TEXT:
        raise PolicyError("a key is the portal's English text")
    if not isinstance(text, str) or not text or text != text.strip():
        raise PolicyError(f"{key!r}: a translation is text without leading or trailing spaces")
    if len(text) > MAX_TEXT:
        raise PolicyError(f"{key!r}: a translation is at most {MAX_TEXT} characters")
    if "<" in text or ">" in text:
        raise PolicyError(f"{key!r}: no markup (< or >) in a translation")
    want, got = PLACEHOLDER.findall(key), PLACEHOLDER.findall(text)
    if sorted(want) != sorted(got) or len(set(got)) != len(got):
        needed = ", ".join("{" + p + "}" for p in want) or "none"
        raise PolicyError(f"{key!r}: the translation keeps the placeholders ({needed}), once each")
    if _numbers(key) != _numbers(text):
        raise PolicyError(f"{key!r}: the translation keeps the same numbers (rule AC08)")


@dataclass(frozen=True, slots=True)
class Language:
    code: str
    name: str  # in English, for staff: "Bangla"
    native: str  # as its speakers write it, on the picker: "বাংলা"
    direction: str  # "ltr" or "rtl"
    enabled: bool  # traders may choose it
    texts: tuple[tuple[str, str], ...] = ()  # (English, translation), by English

    def __post_init__(self) -> None:
        if not isinstance(self.code, str) or not CODE.fullmatch(self.code):
            raise PolicyError("code: a language code such as bn, ar or pt-BR")
        if self.code == DEFAULT or self.code.startswith(DEFAULT + "-"):
            raise PolicyError("English is the built-in default; it is not added or changed")
        for field in ("name", "native"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value or value != value.strip():
                raise PolicyError(f"{field} is text without leading or trailing spaces")
            if len(value) > MAX_NAME or "<" in value or ">" in value:
                raise PolicyError(f"{field} is at most {MAX_NAME} characters, without markup")
        if self.direction not in DIRECTIONS:
            raise PolicyError("direction is ltr or rtl")
        if not isinstance(self.enabled, bool):
            raise PolicyError("enabled is true or false")
        if not isinstance(self.texts, tuple) or len(self.texts) > MAX_TEXTS:
            raise PolicyError(f"at most {MAX_TEXTS} translations")
        english = [pair[0] for pair in self.texts]
        if english != sorted(set(english)):
            raise PolicyError("translations are one per key, in key order")
        for key, text in self.texts:
            check_text(key, text)

    def translated(self) -> dict[str, str]:
        """Its translations of the keys the portal uses now (a key the
        portal no longer uses is kept in the record, not served)."""
        current = keys()
        return {key: text for key, text in self.texts if key in current}


def language(
    code: str,
    name: str,
    native: str,
    direction: str,
    enabled: bool,
    texts: Mapping[str, str],
    *,
    known: frozenset[str] | None = None,
) -> Language:
    """A language from a proposal: translations sorted, empty ones left
    out (untranslated), and only keys the portal uses (`known`)."""
    if not isinstance(texts, Mapping):
        raise PolicyError("texts maps English texts to translations")
    current = keys() if known is None else known
    unknown = sorted(k for k in texts if k not in current)
    if unknown:
        raise PolicyError(f"not a text the portal shows: {unknown[0]!r}")
    if any(not isinstance(v, str) for v in texts.values()):
        raise PolicyError("a translation is text")
    pairs = tuple(sorted((k, v) for k, v in texts.items() if v.strip()))
    return Language(code, name, native, direction, enabled, pairs)


def language_json(lang: Language) -> dict[str, Any]:
    return {
        "code": lang.code,
        "name": lang.name,
        "native": lang.native,
        "direction": lang.direction,
        "enabled": lang.enabled,
        "texts": [[key, text] for key, text in lang.texts],
    }


def language_from_json(value: Mapping[str, Any]) -> Language:
    texts = value["texts"]
    if not isinstance(texts, list) or not all(
        isinstance(p, list) and len(p) == 2 and all(isinstance(s, str) for s in p) for p in texts
    ):
        raise PolicyError("texts are pairs of text")
    return Language(
        value["code"],
        value["name"],
        value["native"],
        value["direction"],
        value["enabled"],
        tuple((p[0], p[1]) for p in texts),
    )


def languages_in_force(settings: Iterable[object]) -> dict[str, Language]:
    """Each language as last approved, by code."""
    out: dict[str, Language] = {}
    for s in settings:
        if isinstance(s, Language):
            out[s.code] = s
    return out


def public_list(languages: Mapping[str, Language]) -> list[dict[str, str]]:
    """The picker (public): English first, then each language switched on,
    by code."""
    shown = [{"code": DEFAULT, "native": "English", "direction": "ltr"}]
    for code in sorted(languages):
        lang = languages[code]
        if lang.enabled:
            shown.append({"code": code, "native": lang.native, "direction": lang.direction})
    return shown


def coverage(lang: Language) -> tuple[int, int]:
    """(keys translated, keys the portal uses)."""
    return len(lang.translated()), len(keys())
