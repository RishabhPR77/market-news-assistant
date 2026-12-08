"""The FastAPI app: the five HTTP endpoints from API_CONTRACT.md.

All five endpoints are real. Each one returns a class from app/schemas.py, so FastAPI
checks every reply against the contract.

Run locally with:  uvicorn app.main:app --port 8000
"""
import logging

from fastapi import FastAPI, HTTPException

from app import db
from app.chat import handle_chat
from app.feed_client import FeedError
from app.gdelt_client import ingest_from_gdelt, is_gdelt_request
from app.ingest import ingest_feed
from app.llm import describe_mode
from app.schemas import (
    ChatRequest,
    ChatResponse,
    IngestRequest,
    IngestResponse,
    ResetResponse,
    SentimentResponse,
    TimelineResponse,
)

# Show our own log lines (feed retries, rejected records) next to uvicorn's.
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

app = FastAPI(title="Market News Assistant")
logging.getLogger(__name__).info("Analyzer: %s", describe_mode())


@app.post("/reset")
def reset() -> ResetResponse:
    """Delete all stored data and chat sessions."""
    with db.open_database() as connection:
        db.delete_everything(connection)
    return ResetResponse(status="ok")


@app.post("/ingest")
def ingest(request: IngestRequest) -> IngestResponse:
    """Read the whole feed and store valid articles. Answers only when ingestion has finished.
    Optional bonus: {"source": "gdelt", "companies": [...]} reads real news from GDELT instead."""
    try:
        if is_gdelt_request(request.source, request.companies):
            result = ingest_from_gdelt(request.companies)
        else:
            result = ingest_feed(request.feed_url)
    except FeedError as error:
        # The feed stayed broken after all retries: say so clearly instead of a bare 500.
        raise HTTPException(status_code=502, detail=str(error))
    return IngestResponse(stored=result.stored, rejected=result.rejected)


@app.get("/companies/{ticker}/timeline")
def timeline(ticker: str) -> TimelineResponse:
    """Return one company's events. An unknown ticker gets an empty list, not an error."""
    with db.open_database() as connection:
        known_ticker = db.find_ticker(connection, ticker)
        events = db.load_events(connection, known_ticker) if known_ticker else []
    return TimelineResponse(ticker=known_ticker or ticker, events=events)


@app.get("/companies/{ticker}/sentiment")
def sentiment(ticker: str) -> SentimentResponse:
    """Return one company's per-article sentiment. An unknown ticker gets an empty list."""
    with db.open_database() as connection:
        known_ticker = db.find_ticker(connection, ticker)
        articles = db.load_sentiments(connection, known_ticker) if known_ticker else []
    return SentimentResponse(ticker=known_ticker or ticker, articles=articles)


@app.post("/chat")
def chat(request: ChatRequest) -> ChatResponse:
    """Answer one chat message, keeping context per session_id (see app/chat.py)."""
    return handle_chat(request.session_id, request.message)
