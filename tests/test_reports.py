"""The transaction log's filters and CSV cells (rule AC20)."""

import re

import pytest

from propfirm.customers.directory import (
    TX_REF_PATTERN,
    TX_STATUSES,
    TX_TYPES,
    TxFilter,
    cents_text,
    export_rows,
    safe_cell,
    utc_text,
)


def test_money_is_written_from_integer_cents() -> None:
    assert [cents_text(c) for c in (0, 5, 123456, -1999)] == ["0.00", "0.05", "1234.56", "-19.99"]


def test_time_is_utc_with_milliseconds_cut() -> None:
    assert utc_text(1_794_492_792_999) == "2026-11-12T14:13:12Z"
    assert utc_text(None) == ""


def test_a_cell_is_never_run_as_a_formula() -> None:
    for text in ("=1+1", "+cmd", "-2", "@SUM(A1)", "\tx", "\rx"):
        assert safe_cell(text) == "'" + text
    assert safe_cell("LITE_10K code SPRING-10") == "LITE_10K code SPRING-10"
    assert safe_cell("") == ""


def test_export_rows_put_the_header_first() -> None:
    row = {
        "ref": "PO00000001", "type": "payout", "cif": "CIF00000001", "acc": None,
        "amount_cents": 25_050, "direction": "out", "status": "failed",
        "remark": "=HYPERLINK(1)", "at": 0, "settled_at": None,
    }  # fmt: skip
    header, cells = export_rows([row])
    assert header[0] == "ref" and len(header) == len(cells)
    assert cells[3:5] == ["", "250.50"]
    assert cells[7] == "'=HYPERLINK(1)"
    assert cells[8:] == ["1970-01-01T00:00:00Z", ""]


def test_filters_number_their_arguments_and_refuse_unknown_values() -> None:
    where, args = TxFilter("payout", "paid", "CIF00000001", " Code ", 10, 20).where(first=3)
    assert where == (
        "type = $3 AND status = $4 AND cif = $5 AND lower(remark) LIKE $6 AND at >= $7 AND at < $8"
    )
    assert args == ["payout", "paid", "CIF00000001", "%code%", 10, 20]
    assert TxFilter().where() == ("TRUE", [])
    with pytest.raises(ValueError):
        TxFilter(type="transfer")
    with pytest.raises(ValueError):
        TxFilter(status="x")


def test_a_reference_and_an_exact_amount_narrow_the_log() -> None:
    """Rule AC06: the Ctrl+K search finds a movement by its ORD or PO
    reference, or every movement of one amount in whole cents."""
    where, args = TxFilter(ref="ORD00000007", amount_cents=25_050).where()
    assert where == "ref = $1 AND amount_cents = $2"
    assert args == ["ORD00000007", 25_050]
    assert TxFilter(amount_cents=0).where() == ("amount_cents = $1", [0])


def test_refunds_and_chargebacks_are_movements_of_the_log() -> None:
    """D-15.37: the log holds every movement the books' cash view counts,
    so refunds, chargebacks, their fees and won returns filter like any
    other, by type, status and RFD or CBK reference."""
    for kind in ("refund", "chargeback", "chargeback_fee", "chargeback_won"):
        assert kind in TX_TYPES
        assert TxFilter(type=kind).where() == ("type = $1", [kind])
    for status in ("proposed", "approved", "rejected", "open", "won", "lost"):
        assert status in TX_STATUSES
    assert len(set(TX_STATUSES)) == len(TX_STATUSES)
    for ref in ("ORD00000001", "PO00000001", "RFD00000001", "CBK00000001"):
        assert re.fullmatch(TX_REF_PATTERN, ref)
    for ref in ("RFD1", "CBK000000001", "ACC00000001", "rfd00000001"):
        assert re.fullmatch(TX_REF_PATTERN, ref) is None
