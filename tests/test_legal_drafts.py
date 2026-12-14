"""The legal drafts (D-15.92) stay drafts: each opens with the draft notice,
names the decision that made it, and says it is not in force."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DRAFTS = ("terms-draft.md", "privacy-draft.md", "risk-disclosure-draft.md")


def test_every_draft_says_it_is_a_draft_for_counsel() -> None:
    for name in DRAFTS:
        text = (ROOT / "docs/legal" / name).read_text()
        assert text.startswith("DRAFT FOR COUNSEL. NOT IN FORCE. NOT LEGAL ADVICE."), name
        assert "D-15.92" in text and "{VERSION}" in text, name


def test_the_drafts_state_the_two_checkout_statements() -> None:
    """The checkout asks the trader to confirm both (D-15.79); the texts
    must say the same."""
    terms = (ROOT / "docs/legal/terms-draft.md").read_text()
    risk = (ROOT / "docs/legal/risk-disclosure-draft.md").read_text()
    for text in (terms, risk):
        assert "simulated" in text
        assert "not a deposit" in text
    assert "not a return on any deposit or investment" in risk


def test_the_owner_has_decided_every_choice() -> None:
    """D-15.93: the owner's choices follow FTMO and FundedNext; none is left
    open in the drafts."""
    for name in DRAFTS:
        text = (ROOT / "docs/legal" / name).read_text()
        assert "CHOICE" not in text, name
    terms = (ROOT / "docs/legal/terms-draft.md").read_text()
    assert "within 14 days of payment if the\n   account has no trade" in terms
    assert "six months" in terms and "30\ndays" in terms
