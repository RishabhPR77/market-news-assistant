"""Small text helpers for the analyzer and the chat: clean HTML, split sentences, match words,
read numbers, normalize chat messages.

Standard library only (re, html).
"""
import html
import re

from app.rules import NUMBER_MULTIPLIERS, WRONG_VALUE_MARKERS

# Tags that start a new line of text (a paragraph, a table row, a list item...).
LINE_BREAK_TAGS = ["p", "div", "br", "tr", "table", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6"]
# Table cells: the cells of one row stay on one line, separated by a space.
CELL_TAGS = ["td", "th"]

SCRIPT_OR_STYLE = re.compile(r"<(script|style)\b.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
LINE_BREAK_TAG = re.compile(r"</?(?:" + "|".join(LINE_BREAK_TAGS) + r")\b[^>]*>", re.IGNORECASE)
# Only the CLOSING cell tag becomes a space (opening and closing would give two spaces).
CELL_END_TAG = re.compile(r"</(?:" + "|".join(CELL_TAGS) + r")\s*>", re.IGNORECASE)
ANY_TAG = re.compile(r"<[^>]+>")

# A sentence ends at . ! or ? followed by a space and a capital letter, quote or bracket.
# Requiring a capital keeps "Rs. 120 crore" in one piece.
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(])")

# 12,000 / 1,20,000 / 482 / 1.5   (not part of a word like "Q3", not inside another number)
NUMBER = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{2,3})+|\d+)(\.\d+)?")
YEAR = re.compile(r"(19|20)\d\d")


def clean_html(body: str) -> str:
    """Turn an HTML body into plain text: tags removed, entities like &amp; decoded.

    Block tags become line breaks, so a sentence never runs across two paragraphs or
    two table rows. Text inside one tag is kept exactly as written, so a sentence we
    quote is also found in the body by anyone who simply strips the tags.
    """
    text = SCRIPT_OR_STYLE.sub("", body)
    text = LINE_BREAK_TAG.sub("\n", text)
    text = CELL_END_TAG.sub(" ", text)
    text = ANY_TAG.sub("", text)
    text = html.unescape(text)
    lines = [line.strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def split_sentences(text: str) -> list[str]:
    """Split clean text into sentences: first by line, then at sentence-ending punctuation."""
    sentences = []
    for line in text.split("\n"):
        for sentence in SENTENCE_END.split(line):
            if sentence.strip():
                sentences.append(sentence.strip())
    return sentences


def normalize_message(message: str) -> str:
    """A chat message in a simple form for matching: lowercase, no apostrophes, punctuation
    turned into spaces, single spaces. "What's up with Falcon?!" -> "whats up with falcon"."""
    text = message.lower().replace("'", "").replace("’", "")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def contains_phrase(text: str, phrase: str) -> bool:
    """True if the phrase appears in the text as whole words, ignoring case and extra spaces."""
    normalized = " ".join(text.lower().split())
    pattern = r"(?<!\w)" + re.escape(phrase.lower()) + r"(?!\w)"
    return re.search(pattern, normalized) is not None


def contains_any(text: str, phrases: list[str]) -> bool:
    """True if at least one of the phrases appears in the text as whole words."""
    return any(contains_phrase(text, phrase) for phrase in phrases)


def is_wrong_value(words_before: list[str]) -> bool:
    """True if the words right before a number mark it as the old or wrong figure ("not 12,000")."""
    last_one = " ".join(words_before[-1:])
    last_two = " ".join(words_before[-2:])
    return last_one in WRONG_VALUE_MARKERS or last_two in WRONG_VALUE_MARKERS


def find_value(sentence: str) -> int | float | None:
    """The main number of a sentence: the first number that is not a percentage,
    not a year, and not marked as the old figure. "lakh", "million" etc. multiply it."""
    for match in NUMBER.finditer(sentence):
        raw_number = match.group(0)
        text_after = sentence[match.end():].lower().strip()
        words_before = [word.strip(",:;()") for word in sentence[: match.start()].lower().split()]
        if text_after.startswith(("%", "per cent", "percent")):
            continue  # a percentage is not a count of units, crore or people
        if YEAR.fullmatch(raw_number):
            continue
        if is_wrong_value(words_before):
            continue
        value = float(raw_number.replace(",", ""))
        next_word = text_after.split()[0].strip(",.;:") if text_after else ""
        value *= NUMBER_MULTIPLIERS.get(next_word, 1)
        return int(value) if value.is_integer() else value
    return None
