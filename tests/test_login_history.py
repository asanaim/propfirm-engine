"""A trader's login history on the trader's file (D-15.39; rule AC19)."""

import pytest

from propfirm.customers.directory import degrees, place
from propfirm.staff.masking import MASK, mask_pii


@pytest.mark.parametrize(
    ("tenths", "text"),
    [
        (0, "0.0"),
        (5, "0.5"),
        (-5, "-0.5"),
        (515, "51.5"),
        (-1, "-0.1"),
        (900, "90.0"),
        (-1800, "-180.0"),
        (237, "23.7"),
    ],
)
def test_a_coordinate_is_written_from_its_integer_tenths(tenths: int, text: str) -> None:
    assert degrees(tenths) == text


def test_a_place_needs_both_coordinates() -> None:
    assert place(515, -1) == "51.5, -0.1"
    assert place(None, -1) is None
    assert place(515, None) is None


def test_an_apprentice_sees_when_and_on_which_device_but_not_where() -> None:
    file = {
        "sign_ins": [
            {"at": 1, "device": "a1b2c3d4", "sign_in_country": "GB", "place": "51.5, -0.1"},
            {"at": 2, "device": "e5f6a7b8", "sign_in_country": None, "place": None},
        ],
        "sign_in_window": {"devices": 2, "countries": 1, "max_devices": 3},
    }
    masked = mask_pii(file)
    assert masked["sign_ins"][0] == {
        "at": 1,
        "device": "a1b2c3d4",
        "sign_in_country": MASK,
        "place": MASK,
    }
    assert masked["sign_ins"][1]["sign_in_country"] is None  # nothing to hide
    assert masked["sign_in_window"] == file["sign_in_window"]  # counts stay
