"""The FastAPI app: the five HTTP endpoints from API_CONTRACT.md.

Phase 2: /reset and /ingest are real. Timeline, sentiment and chat still return
placeholder data in the exact contract shape; later phases fill them in.

Run locally with:  uvicorn app.main:app --port 8000
"""
import logging

from fastapi import FastAPI, HTTPException

from app import db
from app.feed_client import FeedError
from app.ingest import ingest_feed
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


@app.post("/reset")
def reset() -> ResetResponse:
    """Delete all stored data and chat sessions."""
    with db.open_database() as connection:
        db.delete_everything(connection)
    return ResetResponse(status="ok")


@app.post("/ingest")
def ingest(request: IngestRequest) -> IngestResponse:
    """Read the whole feed and store valid articles. Answers only when ingestion has finished."""
    try:
        result = ingest_feed(request.feed_url)
    except FeedError as error:
        # The feed stayed broken after all retries: say so clearly instead of a bare 500.
        raise HTTPException(status_code=502, detail=str(error))
    return IngestResponse(stored=result.stored, rejected=result.rejected)


@app.get("/companies/{ticker}/timeline")
def timeline(ticker: str) -> TimelineResponse:
    """Return the events for one company. Placeholder until Phase 4: no events yet."""
    return TimelineResponse(ticker=ticker, events=[])


@app.get("/companies/{ticker}/sentiment")
def sentiment(ticker: str) -> SentimentResponse:
    """Return per-article sentiment for one company. Placeholder until Phase 4: no articles yet."""
    return SentimentResponse(ticker=ticker, articles=[])


@app.post("/chat")
def chat(request: ChatRequest) -> ChatResponse:
    """Answer one chat message. Placeholder until Phase 5: always says chat is not ready yet."""
    return ChatResponse(
        intent="out_of_scope",
        tickers=[],
        reply="Chat is not implemented yet.",
        article_ids=[],
        needs_confirmation=False,
    )
