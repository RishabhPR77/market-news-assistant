"""Tests for the feed client: pagination and every kind of retry.

httpx.MockTransport stands in for the network, so each test decides exactly what
the "server" answers. time.sleep is replaced so the tests run instantly.
"""
import httpx
import pytest

from app import feed_client
from app.feed_client import (
    FeedError,
    fetch_all_articles,
    fetch_json_with_retries,
    resolve_feed_url,
    timeout_for_attempt,
)

FEED = "http://feed.test"


@pytest.fixture
def recorded_sleeps(monkeypatch) -> list[float]:
    """Replace time.sleep with a function that only records how long we would have waited."""
    sleeps: list[float] = []
    monkeypatch.setattr(feed_client.time, "sleep", sleeps.append)
    return sleeps


def scripted_client(answers: list) -> tuple[httpx.Client, list[httpx.Request]]:
    """A client whose fake server gives the listed answers in order.
    An answer that is an exception is raised instead (e.g. a timeout)."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        """The fake server: gives the next scripted answer."""
        requests.append(request)
        answer = answers[len(requests) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    return httpx.Client(transport=httpx.MockTransport(handler)), requests


def ok(body: dict) -> httpx.Response:
    """A 200 response with a JSON body."""
    return httpx.Response(200, json=body)


def test_follows_cursor_until_it_is_null(recorded_sleeps) -> None:
    """All pages are read, in order, and every record is returned (duplicates included)."""
    client, requests = scripted_client([
        ok({"articles": [{"id": "a1"}, {"id": "a2"}], "next_cursor": "1"}),
        ok({"articles": [{"id": "a2"}, {"id": "a3"}], "next_cursor": "2"}),
        ok({"articles": [{"id": "a4"}], "next_cursor": None}),
    ])
    records = fetch_all_articles(client, FEED)
    assert [record["id"] for record in records] == ["a1", "a2", "a2", "a3", "a4"]
    assert [request.url.params.get("cursor") for request in requests] == [None, "1", "2"]


def test_stops_if_a_cursor_repeats(recorded_sleeps) -> None:
    """A feed that sends the same cursor again must not make us loop forever."""
    client, _ = scripted_client([
        ok({"articles": [{"id": "a1"}], "next_cursor": "1"}),
        ok({"articles": [{"id": "a2"}], "next_cursor": "1"}),
    ])
    assert len(fetch_all_articles(client, FEED)) == 2


def test_429_waits_for_retry_after(recorded_sleeps) -> None:
    """On 429 we wait exactly as long as the Retry-After header says, then retry."""
    client, requests = scripted_client([
        httpx.Response(429, headers={"Retry-After": "3"}, json={"error": "rate limit"}),
        ok({"companies": []}),
    ])
    assert fetch_json_with_retries(client, FEED) == {"companies": []}
    assert recorded_sleeps == [3.0]
    assert len(requests) == 2


def test_500_is_retried_with_backoff(recorded_sleeps) -> None:
    """A server error is retried after a short pause."""
    client, _ = scripted_client([httpx.Response(500, json={}), ok({"ok": True})])
    assert fetch_json_with_retries(client, FEED) == {"ok": True}
    assert recorded_sleeps == [0.5]


def test_broken_json_is_retried(recorded_sleeps) -> None:
    """A 200 with cut-off JSON is treated as a failure and retried."""
    client, _ = scripted_client([
        httpx.Response(200, text='{"articles": [{"id": "n0'),
        ok({"articles": []}),
    ])
    assert fetch_json_with_retries(client, FEED) == {"articles": []}


def test_timeout_is_retried(recorded_sleeps) -> None:
    """A request that times out is retried."""
    client, _ = scripted_client([httpx.ReadTimeout("too slow"), ok({"ok": True})])
    assert fetch_json_with_retries(client, FEED) == {"ok": True}


def test_401_fails_at_once(recorded_sleeps) -> None:
    """A wrong API key will not fix itself, so there is no retry."""
    client, requests = scripted_client([httpx.Response(401, json={"error": "bad key"})])
    with pytest.raises(FeedError):
        fetch_json_with_retries(client, FEED)
    assert len(requests) == 1


def test_gives_up_after_max_attempts(recorded_sleeps) -> None:
    """A feed that never recovers ends in a FeedError, not an endless loop."""
    answers = [httpx.Response(500, json={})] * feed_client.MAX_ATTEMPTS
    client, requests = scripted_client(answers)
    with pytest.raises(FeedError):
        fetch_json_with_retries(client, FEED)
    assert len(requests) == feed_client.MAX_ATTEMPTS


def test_later_attempts_wait_longer_for_an_answer() -> None:
    """The timeout grows (5, 10, 20, 30 s), so a feed that is slow every time still gets read."""
    assert [timeout_for_attempt(attempt) for attempt in range(5)] == [5.0, 10.0, 20.0, 30.0, 30.0]


def test_localhost_is_kept_outside_docker() -> None:
    """Without FEED_LOCALHOST_ALIAS the address is used as given (minus a trailing slash)."""
    assert resolve_feed_url("http://localhost:9000/") == "http://localhost:9000"


def test_localhost_is_rewritten_inside_docker(monkeypatch) -> None:
    """With FEED_LOCALHOST_ALIAS set, localhost points at the host machine instead."""
    monkeypatch.setenv("FEED_LOCALHOST_ALIAS", "host.docker.internal")
    assert resolve_feed_url("http://localhost:9000") == "http://host.docker.internal:9000"
    assert resolve_feed_url("http://127.0.0.1:9000") == "http://host.docker.internal:9000"
    assert resolve_feed_url("http://feed.example:9000") == "http://feed.example:9000"
