"""Documents and their seal (D-15.26)."""

import base64

import pytest

from propfirm.customers.documents import SANDBOX_KEY, Seal, holder_name, kind_of


def test_a_code_names_its_record_and_cannot_be_made_up() -> None:
    seal = Seal(b"k" * 32)
    code = seal.code("PRG00000012")
    assert code.startswith("PRG00000012-") and len(code) == 24
    assert seal.code("PRG00000012") == code  # the same record, the same code
    assert seal.ref_of(code) == "PRG00000012"
    assert seal.ref_of(f"  {code.lower()} ") == "PRG00000012"  # as typed from paper
    tag = code.split("-")[1]
    assert seal.ref_of(f"PRG00000013-{tag}") is None  # another record
    assert seal.ref_of(code[:-1] + ("A" if code[-1] != "A" else "B")) is None
    assert Seal(b"j" * 32).ref_of(code) is None  # another firm's key
    for junk in ("", "PRG12-ABC", "ACC00000001-" + tag, code + "X"):
        assert seal.ref_of(junk) is None
    with pytest.raises(ValueError, match="record"):
        seal.code("ACC00000001")


def test_the_key_comes_from_the_environment_or_the_sandbox() -> None:
    key = base64.b64encode(b"z" * 32).decode()
    assert Seal.from_env({"PROPFIRM_DOCUMENTS_KEY": key}, sandbox=False) == Seal(b"z" * 32)
    assert Seal.from_env({}, sandbox=True) == Seal(SANDBOX_KEY)
    assert Seal.from_env({}, sandbox=False) is None  # production: no key, no codes
    with pytest.raises(ValueError, match="32 bytes"):
        Seal(b"short")


def test_kinds_and_the_name_a_public_check_shows() -> None:
    assert [kind_of(r) for r in ("PRG00000001", "ONB00000001", "PO00000001")] == [
        "pass", "funded", "payout"]  # fmt: skip
    assert holder_name("Ada  Lovelace") == "Ada L."
    assert holder_name("Ada Byron King lovelace") == "Ada L."
    assert holder_name("Plato") == "Plato"
    assert holder_name(" ") == ""
