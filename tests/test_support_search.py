"""The ticket search's LIKE pattern (rule AC06)."""

from propfirm.customers.support import like_contains


def test_the_pattern_is_lower_case_and_matches_anywhere() -> None:
    assert like_contains("Chart Does") == "%chart does%"


def test_wildcards_and_the_escape_character_match_only_themselves() -> None:
    assert like_contains("50%_off") == "%50\\%\\_off%"
    assert like_contains("a\\b") == "%a\\\\b%"
