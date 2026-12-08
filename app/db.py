"""SQLite storage: one small database file that holds the companies and the articles.

Every function takes an open connection, so a caller can do several writes in one
transaction (all of them happen, or none of them do).
"""
import json
import os
import sqlite3
from contextlib import contextmanager
from typing import Iterator

DEFAULT_DB_PATH = "market_news.db"

CREATE_TABLES = [
    """
    CREATE TABLE IF NOT EXISTS companies (
        ticker  TEXT PRIMARY KEY,
        name    TEXT NOT NULL,
        aliases TEXT NOT NULL          -- JSON list of strings
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS articles (
        id           TEXT PRIMARY KEY, -- one row per article id: only its newest version
        version      INTEGER NOT NULL,
        status       TEXT NOT NULL,    -- 'published' or 'withdrawn'
        headline     TEXT NOT NULL,
        body         TEXT NOT NULL,    -- raw body from the feed (may contain HTML)
        source       TEXT NOT NULL,
        published_at TEXT NOT NULL     -- ISO 8601 text, as the feed sent it
    )
    """,
    # The two tables below are rebuilt from scratch after every ingest (see app/events.py).
    """
    CREATE TABLE IF NOT EXISTS events (
        ticker      TEXT NOT NULL,
        event_type  TEXT NOT NULL,
        status      TEXT NOT NULL,
        value       NUMERIC,           -- NUMERIC keeps 21000 an integer and 1.5 a decimal
        date        TEXT NOT NULL,     -- "YYYY-MM-DD"
        article_ids TEXT NOT NULL      -- JSON list of article ids
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS article_sentiments (
        ticker       TEXT NOT NULL,
        article_id   TEXT NOT NULL,
        sentiment    TEXT NOT NULL,
        quote        TEXT NOT NULL,
        published_at TEXT NOT NULL,    -- only used to list the articles in date order
        PRIMARY KEY (ticker, article_id)
    )
    """,
]


def database_path() -> str:
    """Where the database file lives. Tests point MARKET_NEWS_DB at a temporary file."""
    return os.environ.get("MARKET_NEWS_DB", DEFAULT_DB_PATH)


@contextmanager
def open_database() -> Iterator[sqlite3.Connection]:
    """Open the database for one `with` block: commit if the block succeeds,
    roll back if it raises, and always close the connection at the end."""
    connection = sqlite3.connect(database_path())
    connection.row_factory = sqlite3.Row  # rows can be read by column name
    try:
        with connection:  # sqlite3's own context manager: commit or roll back
            for statement in CREATE_TABLES:
                connection.execute(statement)
            yield connection
    finally:
        connection.close()


def delete_everything(connection: sqlite3.Connection) -> None:
    """Remove all stored data (used by POST /reset)."""
    for table in ["articles", "companies", "events", "article_sentiments"]:
        connection.execute(f"DELETE FROM {table}")  # table names are fixed above, not user input


def save_companies(connection: sqlite3.Connection, companies: list[dict]) -> None:
    """Insert companies, or update them if the ticker is already stored."""
    for company in companies:
        connection.execute(
            """
            INSERT INTO companies (ticker, name, aliases) VALUES (?, ?, ?)
            ON CONFLICT(ticker) DO UPDATE SET name = excluded.name, aliases = excluded.aliases
            """,
            (company["ticker"], company["name"], json.dumps(company["aliases"])),
        )


def save_articles(connection: sqlite3.Connection, articles: list[dict]) -> None:
    """Insert articles. If an id is already stored, overwrite it only when the new
    version is higher, so the highest version always wins, even across ingests."""
    for article in articles:
        connection.execute(
            """
            INSERT INTO articles (id, version, status, headline, body, source, published_at)
            VALUES (:id, :version, :status, :headline, :body, :source, :published_at)
            ON CONFLICT(id) DO UPDATE SET
                version = excluded.version,
                status = excluded.status,
                headline = excluded.headline,
                body = excluded.body,
                source = excluded.source,
                published_at = excluded.published_at
            WHERE excluded.version > articles.version
            """,
            article,
        )


def load_companies(connection: sqlite3.Connection) -> list[dict]:
    """All stored companies, sorted by ticker, with aliases as a Python list."""
    rows = connection.execute("SELECT ticker, name, aliases FROM companies ORDER BY ticker")
    return [
        {"ticker": row["ticker"], "name": row["name"], "aliases": json.loads(row["aliases"])}
        for row in rows
    ]


def load_articles(connection: sqlite3.Connection) -> list[dict]:
    """All stored articles (published and withdrawn), sorted by id."""
    rows = connection.execute("SELECT * FROM articles ORDER BY id")
    return [dict(row) for row in rows]


def find_ticker(connection: sqlite3.Connection, ticker: str) -> str | None:
    """The stored ticker that matches, ignoring case ("kovm" finds "KOVM"), or None if unknown."""
    row = connection.execute(
        "SELECT ticker FROM companies WHERE ticker = ? COLLATE NOCASE", (ticker.strip(),)
    ).fetchone()
    return row["ticker"] if row else None


def replace_events_and_sentiments(
    connection: sqlite3.Connection, events: list[dict], sentiments: list[dict]
) -> None:
    """Throw away all events and sentiment rows and store the freshly built ones."""
    connection.execute("DELETE FROM events")
    connection.execute("DELETE FROM article_sentiments")
    for event in events:
        connection.execute(
            "INSERT INTO events (ticker, event_type, status, value, date, article_ids) "
            "VALUES (:ticker, :event_type, :status, :value, :date, :article_ids)",
            {**event, "article_ids": json.dumps(event["article_ids"])},
        )
    for row in sentiments:
        connection.execute(
            "INSERT INTO article_sentiments (ticker, article_id, sentiment, quote, published_at) "
            "VALUES (:ticker, :article_id, :sentiment, :quote, :published_at)",
            row,
        )


def load_events(connection: sqlite3.Connection, ticker: str) -> list[dict]:
    """One company's events in date order, shaped like the timeline contract."""
    rows = connection.execute(
        "SELECT event_type, status, value, date, article_ids FROM events "
        "WHERE ticker = ? ORDER BY date, event_type",
        (ticker,),
    )
    return [{**dict(row), "article_ids": json.loads(row["article_ids"])} for row in rows]


def load_sentiments(connection: sqlite3.Connection, ticker: str) -> list[dict]:
    """One company's per-article sentiment in date order, shaped like the sentiment contract."""
    rows = connection.execute(
        "SELECT article_id, sentiment, quote FROM article_sentiments "
        "WHERE ticker = ? ORDER BY published_at, article_id",
        (ticker,),
    )
    return [dict(row) for row in rows]
