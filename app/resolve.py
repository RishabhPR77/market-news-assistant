"""Which companies a chat message is about.

Order of checks, on the normalized message ("what happened to falcon"):
1. a full company name or a ticker, exactly;
2. a "key word": an alias or the first word of a name ("falcon", "acme"), exactly;
3. a key word with a small typo ("falcn"), using difflib from the standard library;
4. a key word shared by several companies ("acme") is settled by a distinguishing word
   of one name ("foods"), or by the companies this session talked about; otherwise it is
   reported as ambiguous so the chat can ask.
Leftover words that are not filler, intent or company words suggest a company we do not
cover ("what happened to tesla"), so the chat can answer out_of_scope.
Company names always come from the companies table, never from code.
"""
import re
from dataclasses import dataclass, field
from difflib import get_close_matches

from app.rules import CHAT_FILLER_WORDS, INTENT_KEYWORDS
from app.text import contains_phrase, normalize_message

TYPO_CUTOFF = 0.8  # how similar a word must be to a company word (1.0 = identical)
MIN_TYPO_WORD_LENGTH = 4  # shorter words are too easy to confuse ("ace" would look like a typo of "acme")

def build_non_name_words() -> set[str]:
    """Words that never name a company: filler words plus every single-word intent keyword."""
    words = set(CHAT_FILLER_WORDS)
    for keywords in INTENT_KEYWORDS.values():
        words.update(keyword for keyword in keywords if " " not in keyword)
    return words


NON_NAME_WORDS = build_non_name_words()


@dataclass
class Resolution:
    """The companies found in one message."""

    tickers: list[str] = field(default_factory=list)  # companies clearly meant
    candidates: list[str] = field(default_factory=list)  # one shared word, several companies
    has_unknown_words: bool = False  # words that may name a company we do not cover


def append_once(items: list[str], item: str) -> None:
    """Add an item to a list unless it is already there (keeps the order found)."""
    if item not in items:
        items.append(item)


def remove_phrase(text: str, phrase: str) -> str:
    """Take a found name out of the text, so its words are not matched again."""
    return re.sub(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", " ", text)


def key_words(companies: list[dict]) -> dict[str, list[str]]:
    """Map each alias and each name's first word to the tickers that use it."""
    owners: dict[str, list[str]] = {}
    for company in companies:
        first_name_word = normalize_message(company["name"]).split()[:1]
        for key in [normalize_message(alias) for alias in company["aliases"]] + first_name_word:
            if key and company["ticker"] not in owners.setdefault(key, []):
                owners[key].append(company["ticker"])
    return owners


def distinctive_words(ticker: str, candidates: list[str], companies: list[dict]) -> set[str]:
    """Words of this company's name that no other candidate's name has
    ("foods" for Acme Foods when the other candidate is Acme Finance)."""
    names = {c["ticker"]: set(normalize_message(c["name"]).split()) for c in companies}
    others = set()
    for other in candidates:
        if other != ticker:
            others |= names.get(other, set())
    return names.get(ticker, set()) - others


def word_matches(word: str, targets: set[str]) -> bool:
    """True if the word is one of the targets, or a close typo of one."""
    if word in targets:
        return True
    return len(word) >= MIN_TYPO_WORD_LENGTH and bool(get_close_matches(word, list(targets), n=1, cutoff=TYPO_CUTOFF))


def pick_candidate(candidates: list[str], words: list[str], companies: list[dict], last_tickers: list[str]) -> str | None:
    """Settle a shared word: a distinguishing name word in the message wins; otherwise the
    one candidate this session already talked about; otherwise None (still ambiguous)."""
    picked = [
        ticker for ticker in candidates
        if any(word_matches(word, distinctive_words(ticker, candidates, companies)) for word in words)
    ]
    if len(picked) == 1:
        return picked[0]
    remembered = [ticker for ticker in candidates if ticker in last_tickers]
    return remembered[0] if len(remembered) == 1 else None


def resolve_companies(
    message: str,
    companies: list[dict],
    last_tickers: list[str] | None = None,
    clarify_candidates: list[str] | None = None,
) -> Resolution:
    """Find the companies a message is about (see the module docstring for the order)."""
    last_tickers = last_tickers or []
    text = normalize_message(message)
    words = text.split()
    tickers: list[str] = []
    groups: list[list[str]] = []  # each group: the owners of one key word found

    # 1. Full names (longest first) and tickers, exactly.
    for company in sorted(companies, key=lambda c: len(c["name"]), reverse=True):
        name = normalize_message(company["name"])
        if contains_phrase(text, name):
            append_once(tickers, company["ticker"])
            text = remove_phrase(text, name)
    for company in companies:
        ticker_word = company["ticker"].lower()
        # A ticker that is also a common word ("IT", "ON") would match ordinary text: skip those.
        if len(ticker_word) >= 3 and ticker_word not in NON_NAME_WORDS and contains_phrase(text, ticker_word):
            append_once(tickers, company["ticker"])
            text = remove_phrase(text, ticker_word)

    # 2. Key words, exactly (longer keys first, so a two-word alias wins over one word).
    owners = key_words(companies)
    for key in sorted(owners, key=len, reverse=True):
        if contains_phrase(text, key):
            groups.append(owners[key])
            text = remove_phrase(text, key)

    # 3. Key words with a typo.
    single_word_keys = [key for key in owners if " " not in key]
    leftover = []
    for word in text.split():
        if len(word) >= MIN_TYPO_WORD_LENGTH and word not in NON_NAME_WORDS:
            close = get_close_matches(word, single_word_keys, n=1, cutoff=TYPO_CUTOFF)
            if close:
                groups.append(owners[close[0]])
                continue
        leftover.append(word)

    # 4. Shared key words.
    candidates: list[str] = []
    for group in groups:
        if len(group) == 1:
            append_once(tickers, group[0])
            continue
        picked = pick_candidate(group, words, companies, last_tickers)
        if picked:
            append_once(tickers, picked)
        else:
            candidates = group

    # A reply to "Did you mean Acme Foods or Acme Finance?", such as "foods".
    if not tickers and not candidates and clarify_candidates:
        picked = pick_candidate(clarify_candidates, words, companies, [])
        if picked:
            append_once(tickers, picked)
            leftover = [word for word in leftover if not word_matches(word, distinctive_words(picked, clarify_candidates, companies))]

    unknown = [w for w in leftover if len(w) >= 3 and w.isalpha() and w not in NON_NAME_WORDS]
    return Resolution(tickers=tickers, candidates=candidates, has_unknown_words=bool(unknown))
