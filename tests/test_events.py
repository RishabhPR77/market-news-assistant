"""Tests for the event builder and the timeline / sentiment endpoints.

Part 1 checks each merging rule with MADE-UP articles and companies.
Part 2 is the Phase 4 "done when", on the sample data, through the real endpoints.
"""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.events import build_events_and_sentiments
from app.ingest import store_feed_data
from app.main import app

# ---------- Part 1: merging rules, with made-up data ----------

COMPANIES = [
    {"ticker": "BOLT", "name": "Bolt Motors", "aliases": ["Bolt"]},
    {"ticker": "ACMF", "name": "Acme Foods", "aliases": ["Acme"]},
]


def make_article(article_id: str, body: str, published_at: str, status: str = "published") -> dict:
    """A stored article row as the event builder reads it."""
    return {"id": article_id, "headline": "Headline", "body": body,
            "published_at": published_at, "status": status}


def events_of(articles: list[dict], ticker: str = "BOLT") -> list[dict]:
    """The built events of one company, oldest first."""
    events, _ = build_events_and_sentiments(articles, COMPANIES)
    return sorted((e for e in events if e["ticker"] == ticker), key=lambda e: e["date"])


def test_copies_of_one_story_become_one_event() -> None:
    """Two outlets reporting the same recall = one event with both article ids."""
    events = events_of([
        make_article("a1", "Bolt Motors recalled 5,000 bikes.", "2026-11-01T09:00:00+05:30"),
        make_article("a2", "(Syndicated) Bolt Motors recalled 5,000 bikes.", "2026-11-01T11:00:00+05:30"),
    ])
    assert len(events) == 1
    assert events[0]["article_ids"] == ["a1", "a2"]
    assert events[0]["date"] == "2026-11-01"


def test_correction_wins_even_if_a_later_copy_repeats_the_old_number() -> None:
    """A correction's figure beats a later copy that repeats the old figure."""
    events = events_of([
        make_article("a1", "Bolt Motors recalled 5,000 bikes.", "2026-11-01T09:00:00+05:30"),
        make_article("a2", "Correction: the Bolt Motors recall covers 7,000 bikes, not 5,000.",
                     "2026-11-02T09:00:00+05:30"),
        make_article("a3", "Bolt Motors recalled 5,000 bikes.", "2026-11-03T09:00:00+05:30"),
    ])
    assert len(events) == 1
    assert events[0]["value"] == 7000


def test_without_a_correction_the_latest_number_wins() -> None:
    """With no correction, the most recent figure is used."""
    events = events_of([
        make_article("a1", "Bolt Motors signed a deal worth 100 crore.", "2026-11-01T09:00:00+05:30"),
        make_article("a2", "Bolt Motors said the deal is worth 120 crore.", "2026-11-03T09:00:00+05:30"),
    ])
    assert events[0]["value"] == 120


def test_denial_turns_a_rumour_into_denied() -> None:
    """Rumour, then denial = one denied event backed by both articles."""
    events = events_of([
        make_article("a1", "Bolt Motors is in talks to acquire a rival, sources said.", "2026-11-01T09:00:00Z"),
        make_article("a2", "Bolt Motors denied that it plans to acquire a rival.", "2026-11-04T09:00:00Z"),
    ])
    assert [(e["event_type"], e["status"]) for e in events] == [("acquisition", "denied")]
    assert events[0]["article_ids"] == ["a1", "a2"]


def test_later_confirmation_beats_an_earlier_denial() -> None:
    """Rumour, denial, then confirmation = confirmed."""
    events = events_of([
        make_article("a1", "Bolt Motors is in talks to acquire a rival, sources said.", "2026-11-01T09:00:00Z"),
        make_article("a2", "Bolt Motors denied that it plans to acquire a rival.", "2026-11-02T09:00:00Z"),
        make_article("a3", "Bolt Motors will acquire the rival for 50 crore.", "2026-11-05T09:00:00Z"),
    ])
    assert events[0]["status"] == "confirmed"


def test_only_rumours_stay_a_rumour() -> None:
    """With nothing but rumours, the status stays rumour."""
    events = events_of([
        make_article("a1", "Bolt Motors is in talks to acquire a rival, sources said.", "2026-11-01T09:00:00Z"),
    ])
    assert events[0]["status"] == "rumour"


def test_withdrawn_article_supports_nothing() -> None:
    """A withdrawn article gives no event and no sentiment row."""
    articles = [make_article("a1", "Bolt Motors won an order worth 300 crore.", "2026-11-01T09:00:00Z",
                             status="withdrawn")]
    events, sentiments = build_events_and_sentiments(articles, COMPANIES)
    assert events == [] and sentiments == []


def test_same_event_type_far_apart_is_two_events() -> None:
    """Two quarterly results weeks apart are two different events."""
    events = events_of([
        make_article("a1", "Bolt Motors posted a net profit of 10 crore.", "2026-08-01T09:00:00Z"),
        make_article("a2", "Bolt Motors posted a net profit of 12 crore.", "2026-11-01T09:00:00Z"),
    ])
    assert [e["value"] for e in events] == [10, 12]


def test_different_companies_never_merge() -> None:
    """Same day, same event type, different companies = separate events."""
    articles = [
        make_article("a1", "Bolt Motors recalled 100 bikes.", "2026-11-01T09:00:00Z"),
        make_article("a2", "Acme Foods recalled 200 packs.", "2026-11-01T09:00:00Z"),
    ]
    assert events_of(articles, "BOLT")[0]["article_ids"] == ["a1"]
    assert events_of(articles, "ACMF")[0]["article_ids"] == ["a2"]


def test_dates_with_and_without_a_time_zone_can_be_mixed() -> None:
    """'2026-11-01' (no zone) and '...+05:30' must be comparable, not crash."""
    events = events_of([
        make_article("a1", "Bolt Motors recalled 100 bikes.", "2026-11-01"),
        make_article("a2", "Bolt Motors recalled 100 bikes.", "2026-11-02T09:00:00+05:30"),
    ])
    assert events[0]["article_ids"] == ["a1", "a2"]


# ---------- Part 2: Phase 4 "done when", sample data through the endpoints ----------

SAMPLE = json.loads((Path(__file__).resolve().parent.parent / "feed" / "data.json").read_text(encoding="utf-8"))
client = TestClient(app)


def load_sample() -> None:
    """Reset, then store the sample feed exactly as /ingest would (no network needed)."""
    client.post("/reset")
    store_feed_data(SAMPLE["companies"], SAMPLE["articles"])


def timeline(ticker: str) -> list[dict]:
    """The events of one company, read through GET /companies/{ticker}/timeline."""
    return client.get(f"/companies/{ticker}/timeline").json()["events"]


def test_kovrin_is_one_recall_of_21000_with_three_articles() -> None:
    """Two copies and a correction = one recall with the corrected value."""
    load_sample()
    recalls = [e for e in timeline("KOVM") if e["event_type"] == "recall"]
    assert recalls == [{"event_type": "recall", "status": "confirmed", "value": 21000,
                        "date": "2026-11-03", "article_ids": ["n003", "n005", "n008"]}]


def test_nimbus_acquisition_is_denied() -> None:
    """The acquisition rumour (n009) is turned into denied by n014."""
    load_sample()
    acquisitions = [e for e in timeline("NIMG") if e["event_type"] == "acquisition"]
    assert [(e["status"], e["article_ids"]) for e in acquisitions] == [("denied", ["n009", "n014"])]


def test_nimbus_deal_is_165() -> None:
    """Version 2 of n006 revised the deal value to 165."""
    load_sample()
    deals = [e for e in timeline("NIMG") if e["event_type"] == "order_win"]
    assert [e["value"] for e in deals] == [165]


def test_sahyadri_has_no_order_event_because_it_was_withdrawn() -> None:
    """n010 was withdrawn, so it supports no event and has no sentiment row."""
    load_sample()
    assert "order_win" not in [e["event_type"] for e in timeline("SAHT")]
    sentiment_ids = [a["article_id"] for a in client.get("/companies/SAHT/sentiment").json()["articles"]]
    assert "n010" not in sentiment_ids


def test_sentiment_lists_each_article_once_with_a_quote() -> None:
    """One row per article about the company, in date order, each with a quote."""
    load_sample()
    body = client.get("/companies/KOVM/sentiment").json()
    assert body["ticker"] == "KOVM"
    assert [(a["article_id"], a["sentiment"]) for a in body["articles"]] == [
        ("n003", "negative"), ("n005", "negative"), ("n008", "negative"), ("n021", "positive"),
    ]
    assert all(a["quote"] for a in body["articles"])


def test_ticker_is_case_insensitive_and_unknown_ticker_is_empty() -> None:
    """'kovm' finds KOVM; an unknown ticker answers with an empty list."""
    load_sample()
    assert client.get("/companies/kovm/timeline").json()["ticker"] == "KOVM"
    assert client.get("/companies/NOPE/timeline").json() == {"ticker": "NOPE", "events": []}


def test_ingesting_twice_gives_the_same_timeline() -> None:
    """Rebuilding from scratch makes a second ingest change nothing."""
    load_sample()
    before = timeline("ZENF")
    store_feed_data(SAMPLE["companies"], SAMPLE["articles"])
    assert timeline("ZENF") == before


def test_reset_empties_timeline_and_sentiment() -> None:
    """After /reset no events or sentiment rows are left."""
    load_sample()
    client.post("/reset")
    assert timeline("KOVM") == []
    assert client.get("/companies/KOVM/sentiment").json()["articles"] == []
