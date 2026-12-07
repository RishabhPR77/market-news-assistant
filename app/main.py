"""The FastAPI app: the five HTTP endpoints from API_CONTRACT.md.

Phase 1 skeleton: every endpoint already returns the exact contract shape,
but with placeholder data. Later phases replace the placeholders with real logic.

Run locally with:  uvicorn app.main:app --port 8000
"""
from fastapi import FastAPI

from app.schemas import (
    ChatRequest,
    ChatResponse,
    IngestRequest,
    IngestResponse,
    ResetResponse,
    SentimentResponse,
    TimelineResponse,
)

app = FastAPI(title="Market News Assistant")


@app.post("/reset")
def reset() -> ResetResponse:
    """Delete all stored data and chat sessions. Placeholder: nothing is stored yet."""
    return ResetResponse(status="ok")


@app.post("/ingest")
def ingest(request: IngestRequest) -> IngestResponse:
    """Read the whole feed and store valid articles. Placeholder: does not call the feed yet."""
    return IngestResponse(stored=0, rejected=[])


@app.get("/companies/{ticker}/timeline")
def timeline(ticker: str) -> TimelineResponse:
    """Return the events for one company. Placeholder: no events yet."""
    return TimelineResponse(ticker=ticker, events=[])


@app.get("/companies/{ticker}/sentiment")
def sentiment(ticker: str) -> SentimentResponse:
    """Return per-article sentiment for one company. Placeholder: no articles yet."""
    return SentimentResponse(ticker=ticker, articles=[])


@app.post("/chat")
def chat(request: ChatRequest) -> ChatResponse:
    """Answer one chat message. Placeholder: always says chat is not ready yet."""
    return ChatResponse(
        intent="out_of_scope",
        tickers=[],
        reply="Chat is not implemented yet.",
        article_ids=[],
        needs_confirmation=False,
    )
