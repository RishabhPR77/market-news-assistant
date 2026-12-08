"""Tests for the optional GDELT source (app/gdelt_client.py), fully offline.

A saved sample answer (tests/fixtures/gdelt_sample.json: GDELT's real format, with made-up
companies and sites) stands in for the internet through httpx.MockTransport, so the tests and
CI never call GDELT. time.sleep only records the waits, so the tests run instantly.
The sample titles have spaces around punctuation ("5 , 000"), as real GDELT titles do.
"""
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main
from app import gdelt_client
from app.ingest import IngestResult
from app.main import app as fastapi_app
from app.text import find_value

client = TestClient(fastapi_app)
SAMPLE = (Path(__file__).parent / "fixtures" / "gdelt_sample.json").read_text(encoding="utf-8")
SAMPLE_RESULTS = json.loads(SAMPLE)["articles"]
BOLT = {"ticker": "BOLT", "name": "Bolt Motors", "aliases": ["Bolt"]}
ZORA = {"ticker": "ZORA", "name": "Zora Steel", "aliases": []}


@pytest.fixture
def sleeps(monkeypatch) -> list[float]:
    """Replace time.sleep: record how long we would have waited, without waiting."""
    recorded: list[float] = []
    monkeypatch.setattr(gdelt_client.time, "sleep", recorded.append)
    return recorded


def fake_gdelt(monkeypatch, answers: list) -> list[httpx.Request]:
    """Make GDELT a fake server that gives these answers in order (an exception is raised
    instead, e.g. a timeout). Returns the list of requests it receives."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        """The fake server: record the request and give the next answer."""
        requests.append(request)
        answer = answers[len(requests) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def make_fake_client() -> httpx.Client:
        """Stands in for make_gdelt_client."""
        return httpx.Client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(gdelt_client, "make_gdelt_client", make_fake_client)
    return requests


def ids_of_sample() -> list[str]:
    """Our ids for the sample's results, in the same order."""
    return [gdelt_client.to_article(result)["id"] for result in SAMPLE_RESULTS]


def test_result_becomes_a_normal_feed_record() -> None:
    """The title (with its split number joined) is headline AND body, the domain is the source,
    seendate becomes ISO 8601, and the id is "g" + a short hash of the URL (same URL, same id)."""
    record = gdelt_client.to_article(SAMPLE_RESULTS[0])
    title = "Bolt Motors recalls 5,000 scooters over battery fault"  # GDELT sent "5 , 000"
    assert {key: value for key, value in record.items() if key != "id"} == {
        "version": 1,
        "status": "published",
        "headline": title,
        "body": title,
        "source": "news.example.com",
        "published_at": "2026-12-01T09:30:00+00:00",
    }
    assert record["id"].startswith("g") and len(record["id"]) == 13
    assert gdelt_client.to_article({"url": SAMPLE_RESULTS[0]["url"]})["id"] == record["id"]


@pytest.mark.parametrize("title, joined", [
    ("Registrations surge 95 . 5 % to 33 , 420 units", "Registrations surge 95.5 % to 33,420 units"),
    ("A ₹1 , 20 , 000 crore plan", "A ₹1,20,000 crore plan"),  # Indian grouping, in one pass
    ("Tax collections reach Rs 2 . 16 lakh crore", "Tax collections reach Rs 2.16 lakh crore"),
    ("Results due on Nov 23 , 2026", "Results due on Nov 23 , 2026"),  # a date stays as it is
    ("Bolt , Zora shares rise : report", "Bolt , Zora shares rise : report"),  # no numbers
])
def test_numbers_split_by_gdelt_are_joined(title: str, joined: str) -> None:
    """GDELT puts spaces around punctuation, also inside numbers. Only the numbers are joined."""
    assert gdelt_client.join_split_numbers(title) == joined


def test_the_analyzer_reads_the_joined_number() -> None:
    """Why the join matters: "95 . 5 %" was read as 95 and "33 , 420" as 33. Joined, the
    percentage is skipped and the value is 33,420."""
    title = "Registrations surge 95 . 5 % to 33 , 420 units"
    assert find_value(title) == 95  # what the analyzer read before the fix
    assert find_value(gdelt_client.join_split_numbers(title)) == 33420


def test_one_request_per_company_and_5_seconds_before_each(monkeypatch, sleeps: list[float]) -> None:
    """mode=artlist, format=json, the company's name in quotes, and a 5-second wait before
    every request. An empty answer ({} = nothing found) adds no records."""
    requests = fake_gdelt(monkeypatch, [httpx.Response(200, text=SAMPLE), httpx.Response(200, text="{}")])
    with gdelt_client.make_gdelt_client() as fake_client:
        records = gdelt_client.fetch_gdelt_records(fake_client, [BOLT, ZORA])
    assert len(records) == len(SAMPLE_RESULTS)
    assert [request.url.params["query"] for request in requests] == [
        '"Bolt Motors" sourcelang:english', '"Zora Steel" sourcelang:english']
    assert all(request.url.params["mode"] == "artlist" for request in requests)
    assert all(request.url.params["format"] == "json" for request in requests)
    assert str(requests[0].url).startswith(gdelt_client.GDELT_URL + "?")
    assert sleeps == [5, 5]


def test_a_failed_request_is_retried_after_a_longer_wait(monkeypatch, sleeps: list[float]) -> None:
    """A server error is retried, waiting 10 s instead of 5 s (backoff)."""
    fake_gdelt(monkeypatch, [httpx.Response(500), httpx.Response(200, text=SAMPLE)])
    with gdelt_client.make_gdelt_client() as fake_client:
        records = gdelt_client.fetch_gdelt_records(fake_client, [BOLT])
    assert len(records) == len(SAMPLE_RESULTS)
    assert sleeps == [5, 10]


def test_gdelt_that_keeps_failing_gives_502(monkeypatch, sleeps: list[float]) -> None:
    """A timeout, a plain-text error and a 429: after 3 attempts /ingest answers 502."""
    fake_gdelt(monkeypatch, [
        httpx.ReadTimeout("too slow"),
        httpx.Response(200, text="Please limit requests to one every 5 seconds"),
        httpx.Response(429),
    ])
    response = client.post("/ingest", json={"source": "gdelt", "companies": [BOLT]})
    assert response.status_code == 502
    assert "GDELT still failing" in response.json()["detail"]
    assert sleeps == [5, 10, 15]


def test_gdelt_ingest_uses_the_normal_validation_storage_and_analyzer(monkeypatch, sleeps: list[float]) -> None:
    """Bad records are rejected, two reports of one recall merge into one event, a title that
    does not name the company gives it no event, and the quote is the title with its number
    joined (the sample sends "5 , 000" and "₹1 , 200")."""
    fake_gdelt(monkeypatch, [httpx.Response(200, text=SAMPLE)])
    ids = ids_of_sample()
    answer = client.post("/ingest", json={"source": "gdelt", "companies": [BOLT]}).json()
    assert answer == {"stored": 4, "rejected": sorted([ids[4], ids[5]])}  # bad date, empty title
    assert client.get("/companies/BOLT/timeline").json()["events"] == [
        {"event_type": "recall", "status": "confirmed", "value": 5000, "date": "2026-12-01",
         "article_ids": [ids[0], ids[1]]},
        {"event_type": "order_win", "status": "confirmed", "value": 1200, "date": "2026-12-03",
         "article_ids": [ids[2]]},
    ]
    quotes = [row["quote"] for row in client.get("/companies/BOLT/sentiment").json()["articles"]]
    assert quotes == [
        "Bolt Motors recalls 5,000 scooters over battery fault",
        "Bolt Motors recall : 5,000 scooters called back",
        "Bolt Motors wins ₹1,200 crore order from state transport body",
    ]


@pytest.mark.parametrize("body", [
    {"feed_url": "http://feed.test"},
    {"source": "gdelt"},  # no companies
    {"source": "gdelt", "companies": []},  # an empty list
    {"source": "gdelt", "companies": "Bolt Motors"},  # not a list
    {"source": "newsapi", "companies": [BOLT]},  # another source
])
def test_anything_else_reads_the_feed_as_before(monkeypatch, body: dict) -> None:
    """Only {"source": "gdelt", "companies": [...]} uses GDELT; every other body reads the feed."""
    used_feed_urls: list[str] = []

    def fake_ingest_feed(feed_url: str) -> IngestResult:
        """Stands in for the feed and records that it was used."""
        used_feed_urls.append(feed_url)
        return IngestResult(stored=0, rejected=[])

    def no_gdelt(raw_companies: list) -> IngestResult:
        """GDELT must not be used for these bodies."""
        raise AssertionError("GDELT was called")

    monkeypatch.setattr(app.main, "ingest_feed", fake_ingest_feed)
    monkeypatch.setattr(app.main, "ingest_from_gdelt", no_gdelt)
    response = client.post("/ingest", json=body)
    assert response.status_code == 200
    assert response.json() == {"stored": 0, "rejected": []}
    assert len(used_feed_urls) == 1
