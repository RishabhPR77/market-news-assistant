"""Checks that the evaluation files are well-formed, so a typo in a case file cannot make
the eval quietly pass or fail. (The eval itself is run with: python eval/run_eval.py)"""
import json
from pathlib import Path
from typing import get_args

from app.schemas import EventStatus, EventType, Intent, Sentiment

EVAL_DIR = Path(__file__).resolve().parent.parent / "eval"


def load(file_name: str) -> dict | list:
    """Read one JSON file from the eval folder."""
    return json.loads((EVAL_DIR / file_name).read_text(encoding="utf-8"))


FEED = load("eval_feed.json")
ARTICLE_FILE = load("article_cases.json")
CHAT_CASES = load("chat_cases.json")
TICKERS = {company["ticker"] for company in FEED["companies"]}
ARTICLE_IDS = {article["id"] for article in FEED["articles"]}


def test_enough_cases_for_the_assignment() -> None:
    """The brief (ASSIGNMENT.md) asks for at least 25 chat messages and 10 article cases."""
    chat_messages = sum(len(case["turns"]) for case in CHAT_CASES)
    assert chat_messages >= 25
    assert len(ARTICLE_FILE["article_cases"]) >= 10


def test_article_cases_use_real_ids_and_allowed_values() -> None:
    """Every expected article, ticker, event type, status and sentiment exists in the contract."""
    for case in ARTICLE_FILE["article_cases"]:
        assert case["article_id"] in ARTICLE_IDS, case["name"]
        for expect in case["expect"]:
            assert expect["ticker"] in TICKERS, case["name"]
            assert expect["sentiment"] in get_args(Sentiment), case["name"]
            for event_type, status, _value in expect["events"]:
                assert event_type in get_args(EventType) and status in get_args(EventStatus), case["name"]


def test_timeline_cases_use_real_ids_and_allowed_values() -> None:
    """Timeline cases name real tickers and articles, with allowed event types and statuses."""
    for case in ARTICLE_FILE["timeline_cases"]:
        assert case["ticker"] in TICKERS, case["name"]
        assert set(case["sentiment_ids"]) <= ARTICLE_IDS, case["name"]
        for event in case["events"]:
            assert event["event_type"] in get_args(EventType), case["name"]
            assert event["status"] in get_args(EventStatus), case["name"]
            assert set(event["article_ids"]) <= ARTICLE_IDS, case["name"]


def test_chat_cases_use_allowed_intents_and_real_tickers() -> None:
    """Every expected intent is a contract intent and every ticker is in the eval feed."""
    for case in CHAT_CASES:
        for turn in case["turns"]:
            assert turn["intent"] in get_args(Intent), turn["message"]
            assert set(turn["tickers"]) <= TICKERS, turn["message"]
            if turn["intent"] == "out_of_scope":
                assert turn["tickers"] == [], turn["message"]  # the contract says empty
