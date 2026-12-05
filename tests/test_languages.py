"""Language manager (rule AC18, D-15.23): languages and translations as
settings a second person approves; what a translation may not change."""

import subprocess
import sys
from pathlib import Path

import pytest

from propfirm.policy import PolicyError
from propfirm.settings.languages import (
    Language,
    check_text,
    coverage,
    keys,
    language,
    language_from_json,
    language_json,
    languages_in_force,
    public_list,
)
from tests.test_settings import _approve, _staffed, api

ROOT = Path(__file__).resolve().parents[1]
KNOWN = frozenset({"Sign in", "Trading conditions change from {when} UTC:", "Profit split 80%"})


@pytest.mark.skipif(
    not (ROOT / "portal" / "src").is_dir(), reason="the portal's source is not in this image"
)
def test_the_key_list_is_current_with_the_portal() -> None:
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "i18n_keys.py"), "--check"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert {"Sign in", "Sign out", "{brand} home"} <= keys()


@pytest.mark.parametrize(
    ("key", "text"),
    [
        ("Sign in", "সাইন ইন"),
        ("Trading conditions change from {when} UTC:", "{when} UTC থেকে লেনদেনের শর্ত বদলায়:"),
        ("Profit split 80%", "লাভের ভাগ ৮০%"),  # the same number in Bengali digits
        ("Profit split 80%", "نسبة الأرباح ٨٠٪"),  # and in Arabic ones
    ],
)
def test_a_faithful_translation_passes(key: str, text: str) -> None:
    check_text(key, text)


@pytest.mark.parametrize(
    ("key", "text", "why"),
    [
        ("Trading conditions change from {when} UTC:", "শর্ত বদলায়", "placeholders"),
        ("Trading conditions change from {when} UTC:", "{when} {when}", "placeholders"),
        ("Sign in", "{x} সাইন ইন", "placeholders"),
        ("Profit split 80%", "লাভের ভাগ ৯০%", "numbers"),
        ("Profit split 80%", "লাভের ভাগ", "numbers"),
        ("Sign in", "Sign in 2", "numbers"),
        ("Sign in", "<b>সাইন ইন</b>", "markup"),
        ("Sign in", " সাইন ইন", "spaces"),
        ("Sign in", "x" * 1_001, "1000"),
    ],
)
def test_a_translation_cannot_change_what_a_trader_acts_on(key: str, text: str, why: str) -> None:
    with pytest.raises(PolicyError, match=why):
        check_text(key, text)


def bangla(**change: object) -> Language:
    fields: dict[str, object] = {
        "code": "bn", "name": "Bangla", "native": "বাংলা", "direction": "ltr",
        "enabled": True, "texts": {"Sign in": "সাইন ইন", "Profit split 80%": ""},
    } | change  # fmt: skip
    return language(**fields, known=KNOWN)  # type: ignore[arg-type]


def test_a_language_from_a_proposal() -> None:
    lang = bangla()
    assert lang.texts == (("Sign in", "সাইন ইন"),)  # the empty one is untranslated
    assert language_from_json(language_json(lang)) == lang
    with pytest.raises(PolicyError, match="not a text the portal shows"):
        bangla(texts={"Sign on": "x"})
    for code in ("en", "en-GB", "BN", "bangla", "b"):
        with pytest.raises(PolicyError, match=r"English|code"):
            bangla(code=code)
    with pytest.raises(PolicyError, match="direction"):
        bangla(direction="ttb")
    with pytest.raises(PolicyError, match="native"):
        bangla(native="")
    assert bangla(code="pt-BR").code == "pt-BR" and bangla(code="zh-Hant").code == "zh-Hant"


def test_the_picker_shows_english_first_and_only_languages_switched_on() -> None:
    urdu = bangla(code="ur", name="Urdu", native="اردو", direction="rtl", texts={})
    off = bangla(code="hi", name="Hindi", native="हिन्दी", enabled=False, texts={})
    found = languages_in_force([bangla(), urdu, off, bangla(native="বাংলা ভাষা")])
    assert [entry["code"] for entry in public_list(found)] == ["en", "bn", "ur"]
    assert public_list(found)[1]["native"] == "বাংলা ভাষা"  # the later change wins
    assert public_list(found)[2]["direction"] == "rtl"


def test_a_key_the_portal_dropped_is_kept_but_not_served() -> None:
    lang = Language("bn", "Bangla", "বাংলা", "ltr", True,
                    (("A text no longer shown", "পুরনো"), ("Sign in", "সাইন ইন")))  # fmt: skip
    assert lang.translated() == {"Sign in": "সাইন ইন"}
    assert coverage(lang) == (1, len(keys()))


def test_languages_change_by_two_people_and_are_public() -> None:
    kw = _staffed()
    assert api("GET", "/site/languages", signed_in=False, **kw).json() == [
        {"code": "en", "native": "English", "direction": "ltr"}
    ]
    body = {"name": "Bangla", "native": "বাংলা", "direction": "ltr", "enabled": True,
            "texts": {"Sign in": "সাইন ইন", "Sign out": ""},
            "reason": "Bangladesh launch"}  # fmt: skip
    bad = api("PUT", "/admin/languages/bn", body | {"texts": {"Sign in": "<i>x</i>"}}, **kw)
    assert bad.status_code == 422 and "markup" in bad.text, bad.text
    put = api("PUT", "/admin/languages/bn", body, **kw)
    assert put.status_code == 200, put.text
    assert len(api("GET", "/site/languages", signed_in=False, **kw).json()) == 1  # not yet
    assert api("GET", "/site/languages/bn", signed_in=False, **kw).status_code == 404
    _approve(kw, put.json()["proposal"]["id"])
    shown = api("GET", "/site/languages", signed_in=False, **kw).json()
    assert shown[1] == {"code": "bn", "native": "বাংলা", "direction": "ltr"}
    texts = api("GET", "/site/languages/bn", signed_in=False, **kw).json()
    assert texts == {"code": "bn", "direction": "ltr", "texts": {"Sign in": "সাইন ইন"}}
    assert api("GET", "/site/languages/en", signed_in=False, **kw).json()["texts"] == {}
    listed = api("GET", "/admin/languages", **kw).json()
    assert listed["languages"][0]["translated"] == 1 and "Sign in" in listed["keys"]
    assert api("GET", "/admin/languages/bn", **kw).json()["texts"] == {"Sign in": "সাইন ইন"}
    # switched off: kept, not offered (rule AC27)
    off = api("PUT", "/admin/languages/bn", body | {"enabled": False}, **kw)
    _approve(kw, off.json()["proposal"]["id"])
    assert len(api("GET", "/site/languages", signed_in=False, **kw).json()) == 1
    assert api("GET", "/site/languages/bn", signed_in=False, **kw).status_code == 404
    assert api("GET", "/admin/languages/bn", **kw).json()["enabled"] is False


def test_a_trader_cannot_propose_a_language() -> None:
    body = {"name": "Bangla", "native": "বাংলা", "direction": "ltr", "enabled": True,
            "texts": {}, "reason": "x"}  # fmt: skip
    refused = api("PUT", "/admin/languages/bn", body, roles=("trader",), user="trader-1",
                  **_staffed())  # fmt: skip
    assert refused.status_code in (401, 403)


def test_approved_website_words_are_translated_with_their_figures_filled() -> None:
    """The approved English of a website section is a key too; its tokens
    are placeholders the translation keeps, and the figures are filled
    after translation, from the products (rules AC08, AC18)."""
    from tests.test_settings import HERO

    kw = _staffed()
    put = api("PUT", "/admin/site/hero", HERO, **kw)
    _approve(kw, put.json()["proposal"]["id"])
    listed = api("GET", "/admin/languages", **kw).json()
    words = {w["text"]: w["where"] for w in listed["site_keys"]}
    assert words["Keep up to {max_split} of the profit."] == "hero.title_line_2"
    body = {"name": "Bangla", "native": "বাংলা", "direction": "ltr", "enabled": True,
            "texts": {"Keep up to {max_split} of the profit.": "লাভের {max_split} পর্যন্ত রাখুন।",
                      "Sign in": "সাইন ইন"},
            "reason": "website"}  # fmt: skip
    lost = api("PUT", "/admin/languages/bn", body | {"texts": {
        "Keep up to {max_split} of the profit.": "লাভের ৯০% পর্যন্ত রাখুন।"}}, **kw)  # fmt: skip
    assert lost.status_code == 422 and "placeholders" in lost.text, lost.text
    _approve(kw, api("PUT", "/admin/languages/bn", body, **kw).json()["proposal"]["id"])
    english = api("GET", "/site", signed_in=False, **kw).json()["hero"]["fields"]
    bangla = api("GET", "/site?lang=bn", signed_in=False, **kw).json()["hero"]["fields"]
    split = english["title_line_2"].removeprefix("Keep up to ").removesuffix(" of the profit.")
    assert bangla["title_line_2"] == f"লাভের {split} পর্যন্ত রাখুন।"
    assert bangla["button"] == english["button"] == "Choose a challenge"  # untranslated: English
    assert api("GET", "/site?lang=xx", signed_in=False, **kw).json()["hero"] == {
        "fields": english, "items": []}  # fmt: skip
    assert api("GET", "/admin/languages/bn", **kw).json()["translated"] == 2
