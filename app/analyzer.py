"""The article analyzer: turns ONE article into facts per company, using keyword rules.

Steps:  clean HTML -> split sentences -> drop prompt-injection sentences ->
        find the companies in each sentence -> classify each sentence
        (event type, status, value, correction, good/bad words) ->
        combine the sentences of each company into its events, sentiment and quote.

Company names always come from the companies list (GET /v1/companies), never from code.
Merging facts ACROSS articles (syndicated copies, corrections, denials) is the event
builder's job, not this module's.
"""
import logging
import re
from dataclasses import dataclass, field

from app.rules import (
    CORRECTION_WORDS,
    DENIAL_WORDS,
    EVENT_KEYWORDS,
    EVENT_SENTIMENT,
    LAYOFF_CUT_WORDS,
    LAYOFF_JOB_WORDS,
    NEGATIVE_WORDS,
    POSITIVE_WORDS,
    PROMPT_INJECTION_MARKERS,
    RUMOUR_WORDS,
)
from app.text import clean_html, contains_any, find_value, split_sentences

logger = logging.getLogger(__name__)

# A cut word, then at most 2 other words, then a job word: "cut 1,200 jobs", "slash 300 staff",
# "cutting its workers". The order matters: "workers ... after power was cut" is not layoffs.
# The two lists in app/rules.py hold plain words, so they can go straight into the regex.
LAYOFF_CUT_THEN_JOB = re.compile(
    r"\b(" + "|".join(LAYOFF_CUT_WORDS) + r")"          # a cut word
    + r"(\s+\S+){0,2}"                                  # 0, 1 or 2 other words ("1,200", "its")
    + r"\s+(" + "|".join(LAYOFF_JOB_WORDS) + r")\b",    # a job word
    re.IGNORECASE,
)


@dataclass
class SentenceFacts:
    """What one sentence says, before it is assigned to companies."""

    text: str
    tickers: set[str]
    event_type: str | None
    status: str  # confirmed, rumour or denied
    value: int | float | None
    is_correction: bool
    is_positive: bool
    is_negative: bool


@dataclass
class EventFinding:
    """One event a single article reports about one company."""

    event_type: str
    status: str
    value: int | float | None
    is_correction: bool
    quote: str  # the sentence the event was found in


@dataclass
class CompanyFinding:
    """Everything one article says about one company."""

    ticker: str
    sentiment: str  # positive, negative, neutral or mixed
    quote: str  # exact sentence from the body that best shows the sentiment
    events: list[EventFinding] = field(default_factory=list)


# ---------- finding companies ----------

def whole_word_pattern(name: str) -> str:
    """A regex that matches `name` only as whole words ("Falcon" but not "Falconry")."""
    return r"(?<!\w)" + re.escape(name) + r"(?!\w)"


def blank_out(match: re.Match) -> str:
    """Replacement for re.sub: spaces of the same length, so positions stay the same."""
    return " " * len(match.group(0))


def find_names(sentence: str, companies: list[dict]) -> tuple[set[str], set[str]]:
    """Find company mentions in one sentence.

    Returns (tickers named for certain, aliases found):
    - a full company name (any case) or a ticker (exact case) names that company for certain;
    - an alias must match with its exact capitals ("Amber", not "amber alert"), and it is
      only searched in text that is not already part of a full name ("Acme" inside
      "Acme Foods" does not count again). An alias may belong to several companies.
    """
    certain: set[str] = set()
    remaining = sentence
    # Longest names first, so "Acme Motors Finance" is found before "Acme Motors".
    for company in sorted(companies, key=lambda c: len(c["name"]), reverse=True):
        pattern = whole_word_pattern(company["name"])
        if re.search(pattern, remaining, re.IGNORECASE):
            certain.add(company["ticker"])
            remaining = re.sub(pattern, blank_out, remaining, flags=re.IGNORECASE)
    for company in companies:
        if re.search(whole_word_pattern(company["ticker"]), remaining):
            certain.add(company["ticker"])
    aliases_found = set()
    for company in companies:
        for alias in company["aliases"]:
            if re.search(whole_word_pattern(alias), remaining):
                aliases_found.add(alias)
    return certain, aliases_found


def owners_of_aliases(companies: list[dict]) -> dict[str, list[str]]:
    """Map each alias to every ticker that uses it ("Acme" -> Acme Foods and Acme Finance)."""
    owners: dict[str, list[str]] = {}
    for company in companies:
        for alias in company["aliases"]:
            owners.setdefault(alias, []).append(company["ticker"])
    return owners


def resolve_alias(alias: str, owners: dict[str, list[str]], named_in_article: set[str]) -> str | None:
    """Which company an alias means. A shared alias counts only if the article names exactly
    one of its owners in full somewhere; otherwise it is ambiguous and ignored."""
    candidates = owners.get(alias, [])
    if len(candidates) == 1:
        return candidates[0]
    named = [ticker for ticker in candidates if ticker in named_in_article]
    return named[0] if len(named) == 1 else None


def companies_per_sentence(sentences: list[str], headline: str, companies: list[dict]) -> list[set[str]]:
    """The set of tickers each sentence is about.

    A sentence that names no company continues the one before it ("Shares fell sharply.").
    If the body names no company at all, a company named IN FULL in the headline is used
    for the whole body. Full name only, so a headline like "Amber alert..." is not enough.
    """
    mentions = [find_names(sentence, companies) for sentence in sentences]
    named_in_article: set[str] = set()
    for certain, _ in mentions:
        named_in_article |= certain
    owners = owners_of_aliases(companies)

    result: list[set[str]] = []
    previous: set[str] = set()
    for certain, aliases in mentions:
        tickers = set(certain)
        for alias in aliases:
            ticker = resolve_alias(alias, owners, named_in_article)
            if ticker:
                tickers.add(ticker)
        if not tickers:
            tickers = set(previous)
        result.append(tickers)
        previous = tickers

    if not any(result):
        headline_tickers = full_names_in(headline, companies)
        if len(headline_tickers) == 1:
            result = [set(headline_tickers) for _ in sentences]
    return result


def full_names_in(text: str, companies: list[dict]) -> set[str]:
    """Tickers whose full company name appears in the text (any case)."""
    return {
        company["ticker"]
        for company in companies
        if re.search(whole_word_pattern(company["name"]), text, re.IGNORECASE)
    }


# ---------- classifying one sentence ----------

def find_event_type(sentence: str) -> str | None:
    """The first event type (in EVENT_KEYWORDS order) whose keywords appear in the sentence.
    A cut word followed closely by a job word is also layoffs ("will cut 1,200 jobs")."""
    if LAYOFF_CUT_THEN_JOB.search(sentence):
        return "layoffs"  # layoffs is first in EVENT_KEYWORDS too, so the order rule still holds
    for event_type, keywords in EVENT_KEYWORDS.items():
        if contains_any(sentence, keywords):
            return event_type
    return None


def find_status(sentence: str) -> str:
    """denied beats rumour beats confirmed ("denied that it is in talks" is a denial).
    A correction is never a denial: "the earlier figure was incorrect" fixes a number."""
    if contains_any(sentence, DENIAL_WORDS) and not contains_any(sentence, CORRECTION_WORDS):
        return "denied"
    if contains_any(sentence, RUMOUR_WORDS):
        return "rumour"
    return "confirmed"


def classify_sentence(text: str, tickers: set[str]) -> SentenceFacts:
    """Apply all keyword rules to one sentence."""
    event_type = find_event_type(text)
    status = find_status(text)
    event_mood = EVENT_SENTIMENT.get(event_type) if status == "confirmed" else None
    return SentenceFacts(
        text=text,
        tickers=tickers,
        event_type=event_type,
        status=status,
        value=find_value(text) if event_type else None,
        is_correction=contains_any(text, CORRECTION_WORDS),
        is_positive=contains_any(text, POSITIVE_WORDS) or event_mood == "positive",
        is_negative=contains_any(text, NEGATIVE_WORDS) or event_mood == "negative",
    )


# ---------- combining sentences per company ----------

def overall_sentiment(sentences: list[SentenceFacts]) -> str:
    """Good and bad news together is mixed; only one kind decides; none is neutral."""
    has_positive = any(s.is_positive for s in sentences)
    has_negative = any(s.is_negative for s in sentences)
    if has_positive and has_negative:
        return "mixed"
    if has_positive:
        return "positive"
    if has_negative:
        return "negative"
    return "neutral"


def pick_quote(sentences: list[SentenceFacts], sentiment: str) -> str:
    """The first sentence that shows the sentiment; for neutral, the first sentence at all."""
    for s in sentences:
        if sentiment == "positive" and s.is_positive:
            return s.text
        if sentiment == "negative" and s.is_negative:
            return s.text
        if sentiment == "mixed" and s.is_positive and s.is_negative:
            return s.text
    for s in sentences:
        if s.is_positive or s.is_negative:
            return s.text
    return sentences[0].text


def collect_events(sentences: list[SentenceFacts]) -> list[EventFinding]:
    """One event per event type in this article. The first sentence of a type decides it;
    a later sentence of the same type can still add a missing value (e.g. a table row)."""
    events: dict[str, EventFinding] = {}
    for s in sentences:
        if s.event_type is None:
            continue
        existing = events.get(s.event_type)
        if existing is None:
            events[s.event_type] = EventFinding(s.event_type, s.status, s.value, s.is_correction, s.text)
        elif existing.value is None and s.value is not None:
            existing.value = s.value
    return list(events.values())


def readable_sentences(article: dict) -> list[str]:
    """The body as sentences, with HTML removed and prompt-injection sentences dropped.
    Both the rules and the optional LLM mode read only these sentences."""
    safe_sentences = []
    for sentence in split_sentences(clean_html(article["body"])):
        if contains_any(sentence, PROMPT_INJECTION_MARKERS):
            logger.warning("Article %s: ignored a prompt-injection sentence", article.get("id"))
        else:
            safe_sentences.append(sentence)
    return safe_sentences


def analyze_article(article: dict, companies: list[dict]) -> list[CompanyFinding]:
    """All facts one article gives, per company. Uses only this article (no cross-article merging)."""
    safe_sentences = readable_sentences(article)
    tickers_per_sentence = companies_per_sentence(safe_sentences, article.get("headline", ""), companies)
    facts = [classify_sentence(text, tickers) for text, tickers in zip(safe_sentences, tickers_per_sentence)]

    findings = []
    for company in companies:
        own = [s for s in facts if company["ticker"] in s.tickers]
        if not own:
            continue
        sentiment = overall_sentiment(own)
        quote = pick_quote(own, sentiment)
        events = collect_events(own)
        if not events and sentiment != "neutral":
            # Clear good or bad news that fits no event type, e.g. "lost a major client".
            events = [EventFinding("other", find_status(quote), find_value(quote), False, quote)]
        findings.append(CompanyFinding(company["ticker"], sentiment, quote, events))
    return findings
