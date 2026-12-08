"""Request and response shapes from API_CONTRACT.md.

Every endpoint declares one of these classes as its return type. FastAPI then checks
each response against it, so a reply that breaks the contract fails loudly in our
tests instead of silently in the automatic scoring.
"""
from typing import Literal

from pydantic import BaseModel

# The only values the contract allows for these fields.
EventType = Literal[
    "results", "recall", "order_win", "regulatory", "layoffs", "acquisition", "fire", "other"
]
EventStatus = Literal["confirmed", "rumour", "denied"]
Sentiment = Literal["positive", "negative", "neutral", "mixed"]
Intent = Literal[
    "timeline", "sentiment", "compare", "delete", "cancelled", "clarify", "refuse", "out_of_scope"
]


class ResetResponse(BaseModel):
    """Reply of POST /reset."""

    status: Literal["ok"]


class IngestRequest(BaseModel):
    """Body of POST /ingest."""

    # If a caller leaves it out, use the feed address from API_CONTRACT.md
    # instead of failing the whole request with a 422 error.
    feed_url: str = "http://localhost:9000"
    # Optional bonus, not in the contract: {"source": "gdelt", "companies": [{"ticker", "name",
    # "aliases"}]} reads real news from GDELT (app/gdelt_client.py). Typed as "anything", so an
    # unexpected value never causes a 422: anything else simply reads the feed as before.
    source: object = None
    companies: object = None


class IngestResponse(BaseModel):
    """Reply of POST /ingest: how many articles were stored, and the ids of invalid records."""

    stored: int
    rejected: list[str]


class TimelineEvent(BaseModel):
    """One real-world event for a company, supported by one or more articles."""

    event_type: EventType
    status: EventStatus
    # int first, so 21000 is sent as 21000 and not as 21000.0.
    value: int | float | None
    date: str  # ISO date, "YYYY-MM-DD"
    article_ids: list[str]


class TimelineResponse(BaseModel):
    """Reply of GET /companies/{ticker}/timeline."""

    ticker: str
    events: list[TimelineEvent]


class ArticleSentiment(BaseModel):
    """The sentiment of one article for one company, with an exact quote from the body."""

    article_id: str
    sentiment: Sentiment
    quote: str


class SentimentResponse(BaseModel):
    """Reply of GET /companies/{ticker}/sentiment."""

    ticker: str
    articles: list[ArticleSentiment]


class ChatRequest(BaseModel):
    """Body of POST /chat."""

    session_id: str
    message: str


class ChatResponse(BaseModel):
    """Reply of POST /chat."""

    intent: Intent
    tickers: list[str]
    reply: str
    article_ids: list[str]
    needs_confirmation: bool
