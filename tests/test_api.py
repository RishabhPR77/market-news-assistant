"""Phase 1 tests: every endpoint answers with the exact field names from API_CONTRACT.md."""
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app
from app.schemas import TimelineEvent

client = TestClient(app)


def test_reset_returns_ok() -> None:
    """POST /reset answers {"status": "ok"}."""
    response = client.post("/reset")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ingest_returns_stored_and_rejected() -> None:
    """POST /ingest answers with exactly the keys "stored" and "rejected"."""
    response = client.post("/ingest", json={"feed_url": "http://localhost:9000"})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"stored", "rejected"}
    assert isinstance(body["stored"], int)
    assert isinstance(body["rejected"], list)


def test_ingest_works_without_feed_url() -> None:
    """A missing feed_url falls back to the default instead of a 422 error."""
    response = client.post("/ingest", json={})
    assert response.status_code == 200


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
