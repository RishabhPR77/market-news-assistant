"""Tests for the text helpers: HTML cleaning, sentence splitting, word matching, numbers."""
import pytest

from app.text import clean_html, contains_phrase, find_value, split_sentences


def test_clean_html_removes_tags_and_decodes_entities() -> None:
    """Tags go, &amp; becomes &, paragraphs become separate lines."""
    body = "<p>Profit rose.</p><p>Demand was steady &amp; healthy.</p>"
    assert clean_html(body) == "Profit rose.\nDemand was steady & healthy."


def test_clean_html_keeps_table_rows_on_one_line() -> None:
    """Cells of one row are joined by a space; each row is its own line."""
    body = "<table><tr><td>Quarter</td><td>Revenue</td></tr><tr><td>Q3</td><td>482</td></tr></table>"
    assert clean_html(body) == "Quarter Revenue\nQ3 482"


def test_clean_html_drops_scripts() -> None:
    """Script content is not article text."""
    assert clean_html("<p>Hello.</p><script>alert('x')</script>") == "Hello."


def test_plain_text_is_unchanged() -> None:
    """A body without HTML comes back as it was."""
    assert clean_html("No HTML here.") == "No HTML here."


def test_split_sentences() -> None:
    """Splits at '. ' before a capital letter, but not inside 'Rs. 120'."""
    text = "Profit was Rs. 120 crore. Shares rose."
    assert split_sentences(text) == ["Profit was Rs. 120 crore.", "Shares rose."]


def test_contains_phrase_matches_whole_words_only() -> None:
    """'fire' is found in 'a fire broke out' but not in 'fired' or 'ceasefire'."""
    assert contains_phrase("A fire broke out.", "fire")
    assert not contains_phrase("The CEO was fired.", "fire")
    assert not contains_phrase("A ceasefire held.", "fire")
    assert contains_phrase("It will  Lay   Off staff", "lay off")


@pytest.mark.parametrize("sentence, expected", [
    ("A recall of 12,000 scooters.", 12000),
    ("The recall covers 21,000 units, not 12,000 as reported earlier.", 21000),
    ("Deal value revised from 140 crore to 165 crore.", 165),
    ("Net profit of 120 crore.", 120),
    ("Profit fell 18% on weak demand.", None),
    ("Profit fell 18 per cent.", None),
    ("It will recall 1.5 lakh units.", 150000),
    ("An order worth 1,20,000 units.", 120000),
    ("The plan for 2026 is a 300 crore order.", 300),
    ("Revenue in Q3 was flat.", None),
    ("No numbers at all.", None),
])
def test_find_value(sentence: str, expected: object) -> None:
    """The main number: skips percentages, years, 'Q3' and the old figure in a correction."""
    assert find_value(sentence) == expected


def test_find_value_keeps_whole_numbers_as_int() -> None:
    """12,000 is returned as the int 12000, not 12000.0."""
    assert isinstance(find_value("A recall of 12,000 units."), int)
