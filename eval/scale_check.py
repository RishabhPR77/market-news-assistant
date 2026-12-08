"""Scale check: how ingest and chat times grow with the number of articles.

Run from the project folder:  python eval/scale_check.py 1000 10000 100000

For each size N it makes N fake articles by copying the sample feed's valid, published articles
with new ids and later dates (ARTICLES_PER_DAY per day), stores them the way POST /ingest does
(without the network), and measures:
- the time to store everything and rebuild all events,
- how many events there are, and how many articles the biggest event has,
- one timeline request and one chat message for the most-covered company.
Each size uses its own temporary database. The numbers are used in NOTES.md.
"""
import json
import logging
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # lets "import app" work when run as a script

from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402
from app.ingest import split_valid_and_rejected, store_feed_data  # noqa: E402
from app.main import app  # noqa: E402

ARTICLES_PER_DAY = 100
for key_name in ["GEMINI_API_KEY", "OPENAI_API_KEY"]:
    os.environ.pop(key_name, None)  # rules mode only: never send 1 lakh articles to a paid LLM
logging.disable(logging.CRITICAL)  # thousands of log lines would distort the timing


def make_articles(sample_articles: list[dict], count: int) -> list[dict]:
    """`count` fake articles: copies of the sample articles with new ids, and dates that move
    one day forward every ARTICLES_PER_DAY articles."""
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    articles = []
    for number in range(count):
        article = dict(sample_articles[number % len(sample_articles)])
        article["id"] = f"s{number:06d}"
        article["version"] = 1
        article["published_at"] = (start + timedelta(days=number // ARTICLES_PER_DAY)).isoformat()
        articles.append(article)
    return articles


def measure(count: int, companies: list[dict], sample_articles: list[dict]) -> dict:
    """Store `count` fake articles in a fresh database and time the main operations."""
    database = Path(tempfile.mkdtemp()) / "scale.db"
    os.environ["MARKET_NEWS_DB"] = str(database)
    articles = make_articles(sample_articles, count)

    started = time.perf_counter()
    store_feed_data(companies, articles)
    ingest_seconds = time.perf_counter() - started

    with db.open_database() as connection:
        event_count = connection.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        biggest_event = connection.execute("SELECT MAX(json_array_length(article_ids)) FROM events").fetchone()[0]
        busiest = connection.execute(
            "SELECT ticker FROM article_sentiments GROUP BY ticker ORDER BY COUNT(*) DESC LIMIT 1"
        ).fetchone()[0]

    client = TestClient(app)
    started = time.perf_counter()
    client.get(f"/companies/{busiest}/timeline")
    timeline_ms = 1000 * (time.perf_counter() - started)
    started = time.perf_counter()
    answer = client.post("/chat", json={"session_id": "scale", "message": f"what happened to {busiest}"}).json()
    chat_ms = 1000 * (time.perf_counter() - started)

    size_mb = round(database.stat().st_size / 1024 / 1024, 1)
    database.unlink()  # the temporary database (37 MB at 1 lakh articles) is no longer needed
    return {
        "articles": count,
        "ingest_seconds": round(ingest_seconds, 1),
        "events": event_count,
        "biggest_event_articles": biggest_event,
        "timeline_ms": round(timeline_ms, 1),
        "chat_ms": round(chat_ms, 1),
        "chat_reply_kb": round(len(json.dumps(answer)) / 1024, 1),
        "database_mb": size_mb,
    }


def main() -> None:
    """Measure every size given on the command line and print one line per size."""
    sample = json.loads((ROOT / "feed" / "data.json").read_text(encoding="utf-8"))
    valid, _rejected = split_valid_and_rejected(sample["articles"])
    published = [article for article in valid if article["status"] == "published"]
    sizes = [int(size) for size in sys.argv[1:]] or [1000, 10000]
    for size in sizes:
        print(measure(size, sample["companies"], published), flush=True)


if __name__ == "__main__":
    main()
