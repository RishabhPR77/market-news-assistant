"""Endpoint tests: every endpoint answers with the exact field names from API_CONTRACT.md.

The feed itself is replaced by a fake here; tests/test_ingest_live.py uses the real one.
"""
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import app.main
from app.feed_client import FeedError
from app.ingest import IngestResult
from app.main import app as fastapi_app
from app.schemas import TimelineEvent

client = TestClient(fastapi_app)


def test_reset_returns_ok() -> None:
    """POST /reset answers {"status": "ok"}."""
    response = client.post("/reset")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ingest_returns_stored_and_rejected(monkeypatch) -> None:
    """POST /ingest answers with exactly the keys "stored" and "rejected"."""
    used_urls = []

    def fake_ingest_feed(feed_url: str) -> IngestResult:
        """Stands in for the real ingest and records the feed_url it got."""
        used_urls.append(feed_url)
        return IngestResult(stored=3, rejected=["x2"])

    monkeypatch.setattr(app.main, "ingest_feed", fake_ingest_feed)
    response = client.post("/ingest", json={"feed_url": "http://feed.example:1234"})
    assert response.status_code == 200
    assert response.json() == {"stored": 3, "rejected": ["x2"]}
    assert used_urls == ["http://feed.example:1234"]


def test_ingest_works_without_feed_url(monkeypatch) -> None:
    """A missing feed_url falls back to the contract's default instead of a 422 error."""
    used_urls = []

    def fake_ingest_feed(feed_url: str) -> IngestResult:
        """Stands in for the real ingest and records the feed_url it got."""
        used_urls.append(feed_url)
        return IngestResult(stored=0, rejected=[])

    monkeypatch.setattr(app.main, "ingest_feed", fake_ingest_feed)
    response = client.post("/ingest", json={})
    assert response.status_code == 200
    assert used_urls == ["http://localhost:9000"]


def test_ingest_reports_502_when_feed_stays_broken(monkeypatch) -> None:
    """If the feed fails even after all retries, /ingest answers 502 with the reason."""

    def broken_ingest_feed(feed_url: str) -> IngestResult:
        """Stands in for a feed that stays broken after all retries."""
        raise FeedError("Feed still failing after 8 attempts")

    monkeypatch.setattr(app.main, "ingest_feed", broken_ingest_feed)
    response = client.post("/ingest", json={"feed_url": "http://localhost:9000"})
    assert response.status_code == 502
    assert "still failing" in response.json()["detail"]


def test_timeline_shape() -> None:
    """GET /companies/{ticker}/timeline echoes the ticker and has an "events" list."""
    response = client.get("/companies/ABCD/timeline")
    assert response.status_code == 200
    assert response.json() == {"ticker": "ABCD", "events": []}


def test_sentiment_shape() -> None:
    """GET /companies/{ticker}/sentiment echoes the ticker and has an "articles" list."""
    response = client.get("/companies/ABCD/sentiment")
    assert response.status_code == 200
    assert response.json() == {"ticker": "ABCD", "articles": []}


def test_chat_shape() -> None:
    """POST /chat answers with exactly the five contract keys."""
    response = client.post("/chat", json={"session_id": "s1", "message": "hello"})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"intent", "tickers", "reply", "article_ids", "needs_confirmation"}
    assert isinstance(body["needs_confirmation"], bool)


def test_chat_without_message_is_rejected() -> None:
    """A chat request with no message is invalid input (422)."""
    response = client.post("/chat", json={"session_id": "s1"})
    assert response.status_code == 422


def test_timeline_event_rejects_unknown_event_type() -> None:
    """The schema only allows the event types listed in the contract."""
    with pytest.raises(ValidationError):
        TimelineEvent(
            event_type="merger", status="confirmed", value=None, date="2026-11-03", article_ids=[]
        )


def test_timeline_event_keeps_whole_numbers_as_int() -> None:
    """A value of 21000 must be sent as 21000, not 21000.0."""
    event = TimelineEvent(
        event_type="recall", status="confirmed", value=21000, date="2026-11-03", article_ids=["n1"]
    )
    assert event.model_dump()["value"] == 21000
    assert isinstance(event.model_dump()["value"], int)
