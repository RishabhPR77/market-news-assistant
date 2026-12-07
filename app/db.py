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
    connection.execute("DELETE FROM articles")
    connection.execute("DELETE FROM companies")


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
