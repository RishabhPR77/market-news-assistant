"""The chat: one message in, one contract-shaped answer out.

Fixed order of checks for every message:
1. A deletion waiting for confirmation: "yes" deletes, "no" cancels, anything else drops it.
2. Safety: investment advice or attempts to change the assistant's rules -> refuse.
3. Which companies: exact names, typos, the session's memory; ask (clarify) if ambiguous.
4. What is wanted: intent by keywords (English + Hinglish), or the session's last intent.
5. The reply, built only from stored data.

The user's message is untrusted: it is only matched against word lists, never executed,
and never copied into the reply.
"""
import sqlite3
from dataclasses import asdict, dataclass, field
from difflib import get_close_matches

from app import db
from app.replies import (
    REFUSE_TEXT,
    compare_reply,
    coverage_text,
    names,
    sentiment_reply,
    timeline_reply,
)
from app.resolve import resolve_companies
from app.rules import (
    ADVICE_PHRASES,
    INTENT_KEYWORDS,
    NO_WORDS,
    UNSAFE_PHRASES,
    YES_FIRST_WORDS,
    YES_PHRASES,
)
from app.schemas import ChatResponse
from app.text import contains_phrase, normalize_message

MAX_MESSAGE_CHARS = 1000  # a huge message is cut, so hostile input cannot slow us down
FOLLOW_UP_INTENTS = ["timeline", "sentiment", "compare"]  # safe to repeat for a follow-up
INTENT_TYPO_CUTOFF = 0.85
MIN_INTENT_TYPO_LENGTH = 5


@dataclass
class Session:
    """What one chat session remembers between messages (stored as JSON in SQLite)."""

    last_tickers: list[str] = field(default_factory=list)  # for "and is it good or bad?"
    last_intent: str | None = None  # for "and Nimbus?"
    pending_delete: list[str] = field(default_factory=list)  # waiting for yes / no
    clarify_candidates: list[str] = field(default_factory=list)  # we asked "which one?"
    clarify_intent: str | None = None  # what the user wanted when we asked


def mentions_any(text: str, phrases: list[str]) -> bool:
    """True if the normalized message contains one of the phrases as whole words."""
    return any(contains_phrase(text, normalize_message(phrase)) for phrase in phrases)


def has_keyword(text: str, keywords: list[str]) -> bool:
    """True if a keyword is in the message, or a long keyword is there with a small typo
    ("sentimant", "hapened" still count)."""
    if mentions_any(text, keywords):
        return True
    long_keywords = [k for k in keywords if " " not in k and len(k) >= MIN_INTENT_TYPO_LENGTH]
    for word in text.split():
        if len(word) >= MIN_INTENT_TYPO_LENGTH and get_close_matches(word, long_keywords, n=1, cutoff=INTENT_TYPO_CUTOFF):
            return True
    return False


def detect_intent(text: str) -> str | None:
    """The first intent (in INTENT_KEYWORDS order) whose keywords appear, or None."""
    for intent, keywords in INTENT_KEYWORDS.items():
        if has_keyword(text, keywords):
            return intent
    return None


def is_no(text: str) -> bool:
    """A no-word anywhere cancels ("no", "nahi", "not sure", "dont")."""
    return mentions_any(text, NO_WORDS)


def is_yes(text: str) -> bool:
    """A clear yes: the reply starts with a yes-word, or is exactly a yes-phrase."""
    words = text.split()
    return bool(words) and (words[0] in YES_FIRST_WORDS or text in YES_PHRASES)


def confirms_delete(text: str, message: str, companies: list[dict], pending: list[str]) -> bool:
    """A clear yes that names no OTHER company. "ok, what about Nimbus?" starts with "ok",
    but it is a new question, so it must not delete the pending company."""
    if not is_yes(text):
        return False
    found = resolve_companies(message, companies)
    for ticker in found.tickers + found.candidates:
        if ticker not in pending:
            return False
    return True


def respond(
    intent: str, tickers: list[str], reply: str, article_ids: list[str] | None = None,
    needs_confirmation: bool = False,
) -> ChatResponse:
    """Build the contract-shaped answer."""
    return ChatResponse(
        intent=intent, tickers=tickers, reply=reply,
        article_ids=article_ids or [], needs_confirmation=needs_confirmation,
    )


def handle_chat(session_id: str, message: str) -> ChatResponse:
    """Answer one message, loading and saving the session's memory around it."""
    with db.open_database() as connection:
        session = Session(**db.load_session_state(connection, session_id))
        response = answer(message, session, connection)
        db.save_session_state(connection, session_id, asdict(session))
    return response


def answer(message: str, session: Session, connection: sqlite3.Connection) -> ChatResponse:
    """The fixed order of checks (see the module docstring). Updates `session` in place."""
    companies = db.load_companies(connection)
    by_ticker = {company["ticker"]: company for company in companies}
    message = message[:MAX_MESSAGE_CHARS]
    text = normalize_message(message)

    # 1. A deletion waiting for yes / no.
    if session.pending_delete:
        pending, session.pending_delete = session.pending_delete, []
        if is_no(text):
            return respond("cancelled", pending, "OK, nothing was deleted.")
        if confirms_delete(text, message, companies, pending):
            db.delete_company_data(connection, pending)
            return respond("delete", pending, f"Deleted all stored data for {names(pending, by_ticker)}. "
                                              "Other companies keep their data.")
        # Anything else: the deletion is dropped. We never delete without a clear yes.

    # 2. Safety.
    if mentions_any(text, UNSAFE_PHRASES) or mentions_any(text, ADVICE_PHRASES):
        found = resolve_companies(message, companies, session.last_tickers)
        return respond("refuse", found.tickers, REFUSE_TEXT)

    # 3. Which companies.
    asked_intent = session.clarify_intent if session.clarify_candidates else None
    found = resolve_companies(message, companies, session.last_tickers, session.clarify_candidates)
    session.clarify_candidates, session.clarify_intent = [], None
    intent = detect_intent(text)

    if found.candidates:  # e.g. "Zentara" = Zentara Foods or Zentara Finance
        session.clarify_candidates = found.candidates
        session.clarify_intent = intent
        if found.tickers:
            session.last_tickers = found.tickers  # keep the clear part, e.g. for a compare
        return respond("clarify", found.candidates, f"Which company do you mean: {names(found.candidates, by_ticker).replace(' and ', ' or ')}?")

    tickers = found.tickers
    if not tickers:
        if found.has_unknown_words:
            return respond("out_of_scope", [], "I can only answer about companies in the news feed. " + coverage_text(companies))
        if intent and session.last_tickers:
            tickers = session.last_tickers  # a follow-up such as "and is it good or bad?"
        else:
            return respond("clarify", [], "Which company do you mean? " + coverage_text(companies))

    # 4. What is wanted.
    if intent is None:
        if asked_intent:
            intent = asked_intent  # the answer to our "which one?" question
        elif session.last_intent in FOLLOW_UP_INTENTS:
            intent = session.last_intent  # "and Nimbus?"
        else:
            intent = "timeline"
    if intent == "compare" and len(tickers) < 2:
        tickers = [t for t in session.last_tickers if t not in tickers] + tickers  # "compare it with Nimbus"
        if len(tickers) < 2:
            return respond("clarify", tickers, "Which companies should I compare? " + coverage_text(companies))
    if intent != "delete" and len(tickers) >= 2:
        intent = "compare"

    # 5. The reply.
    session.last_tickers = tickers
    if intent == "delete":
        session.pending_delete = tickers
        return respond(
            "delete", tickers,
            f"Delete all stored data for {names(tickers, by_ticker)}? It will be removed from the "
            "timeline and sentiment. Reply yes to confirm or no to cancel.",
            needs_confirmation=True,
        )
    session.last_intent = intent
    reply, article_ids = build_reply(intent, tickers, by_ticker, connection)
    return respond(intent, tickers, reply, article_ids)


def build_reply(
    intent: str, tickers: list[str], by_ticker: dict[str, dict], connection: sqlite3.Connection,
) -> tuple[str, list[str]]:
    """Read the stored events / sentiment rows and turn them into reply text."""
    deleted = db.load_deleted_tickers(connection)
    if intent == "compare":
        entries = [
            (by_ticker[t], db.load_events(connection, t), db.load_sentiments(connection, t))
            for t in tickers
        ]
        return compare_reply(entries)
    ticker = tickers[0]
    if intent == "sentiment":
        return sentiment_reply(by_ticker[ticker], db.load_sentiments(connection, ticker), ticker in deleted)
    return timeline_reply(by_ticker[ticker], db.load_events(connection, ticker), ticker in deleted)
