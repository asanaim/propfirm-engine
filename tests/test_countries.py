"""ISO 3166-1 codes held in the engine (propfirm.customers.countries, D-15.21)."""

import importlib.resources

from propfirm.customers.countries import ALPHA2, ALPHA3_TO_ALPHA2, alpha2


def iana_alpha2() -> set[str]:
    """The alpha-2 codes in the IANA time zone database's iso3166.tab
    (public domain), as shipped in the tzdata package."""
    text = importlib.resources.files("tzdata").joinpath("zoneinfo", "iso3166.tab").read_text()
    return {line.split("\t")[0] for line in text.splitlines() if line and line[0] != "#"}


def test_alpha2_set_matches_the_iana_table() -> None:
    assert len(ALPHA2) == 249
    assert iana_alpha2() == set(ALPHA2)


def test_alpha3_codes_are_well_formed_and_one_to_one() -> None:
    assert len(ALPHA3_TO_ALPHA2) == 249
    assert all(len(a) == 3 and a.isalpha() and a.isupper() for a in ALPHA3_TO_ALPHA2)
    assert len(set(ALPHA3_TO_ALPHA2.values())) == 249


def test_known_pairs() -> None:
    known = {"BGD": "BD", "IND": "IN", "DEU": "DE", "GBR": "GB", "USA": "US", "ARE": "AE",
             "PAK": "PK", "SGP": "SG", "CHE": "CH", "KOR": "KR", "XKX": None}  # fmt: skip
    for alpha3, expected in known.items():
        assert ALPHA3_TO_ALPHA2.get(alpha3) == expected, alpha3


def test_alpha2_normalises_and_rejects() -> None:
    assert (alpha2("BGD"), alpha2("ind"), alpha2(" de "), alpha2("XXX"), alpha2(None)) == (
        "BD", "IN", "DE", None, None)  # fmt: skip
    assert (alpha2(""), alpha2("ZZ"), alpha2("D"), alpha2("DEUT")) == (None, None, None, None)
