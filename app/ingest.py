"""Ingestion: read the feed, drop invalid records, keep the newest version of each article, store.

The whole feed is fetched first and written in ONE transaction at the end, so a feed
that fails halfway leaves the database exactly as it was before.

In LLM mode (see app/llm.py), new article versions are sent to the LLM BEFORE that
transaction, so slow network calls never hold the database lock.
"""
import logging
import time
from dataclasses import dataclass
from datetime import datetime

from app import db
from app.events import rebuild_events
from app.feed_client import (
    fetch_all_articles,
    fetch_companies,
    make_feed_client,
    resolve_feed_url,
)
from app.llm import OutOfTime, analyze_with_llm, findings_to_json, llm_settings

logger = logging.getLogger(__name__)

REQUIRED_TEXT_FIELDS = ("id", "headline", "body")
# LLM mode: the most time one ingest spends on LLM calls. A free-tier key is rate limited, and a
# client may wait only 120 s for POST /ingest (samples/check.py does), so the LLM must not use it all.
LLM_TIME_BUDGET_SECONDS = 60


@dataclass
class IngestResult:
    """What POST /ingest reports back."""

    stored: int
    rejected: list[str]


def is_iso_8601(value: object) -> bool:
    """True if the value is an ISO 8601 date or date-time string, e.g. "2026-11-02T09:30:00+05:30"."""
    if not isinstance(value, str):
        return False
    try:
        datetime.fromisoformat(value)  # Python 3.11+ reads the ISO 8601 formats, "Z" included
    except ValueError:
        return False
    return True


def find_problem(record: object) -> str | None:
    """Why a feed record is invalid (API_CONTRACT.md rules), or None if it is valid."""
    if not isinstance(record, dict):
        return "record is not a JSON object"
    for field in REQUIRED_TEXT_FIELDS:
        value = record.get(field)
        if not isinstance(value, str) or not value.strip():
            return f"missing or empty {field}"
    if not is_iso_8601(record.get("published_at")):
        return "published_at is not ISO 8601"
    return None


def version_of(record: dict) -> int:
    """The record's version as a number. A missing or unreadable version counts as 0 (oldest)."""
    try:
        return int(record.get("version"))
    except (TypeError, ValueError):
        return 0


def split_valid_and_rejected(records: list) -> tuple[list[dict], list[str]]:
    """Separate valid records from invalid ones. Returns (valid records, sorted rejected ids).
    An invalid record without a usable id cannot be named, so it is only logged."""
    valid: list[dict] = []
    rejected_ids: set[str] = set()  # a set, because the feed repeats records
    for record in records:
        problem = find_problem(record)
        if problem is None:
            valid.append(record)
            continue
        record_id = record.get("id") if isinstance(record, dict) else None
        logger.info("Rejected record %r: %s", record_id, problem)
        if isinstance(record_id, str) and record_id.strip():
            rejected_ids.add(record_id)
    return valid, sorted(rejected_ids)


def pick_latest_versions(records: list[dict]) -> dict[str, dict]:
    """Keep one record per id: the one with the highest version, whatever order they came in."""
    latest: dict[str, dict] = {}
    for record in records:
        current = latest.get(record["id"])
        if current is None or version_of(record) > version_of(current):
            latest[record["id"]] = record
    return latest


def to_article_row(record: dict) -> dict:
    """Turn a valid feed record into a row for the articles table."""
    # Anything other than "withdrawn" is treated as published, as the contract has only these two.
    is_withdrawn = str(record.get("status", "")).strip().lower() == "withdrawn"
    return {
        "id": record["id"],
        "version": version_of(record),
        "status": "withdrawn" if is_withdrawn else "published",
        "headline": record["headline"],
        "body": record["body"],
        "source": str(record.get("source") or ""),
        "published_at": record["published_at"],
    }


def clean_companies(raw_companies: list) -> list[dict]:
    """Keep companies that have a ticker and a name; keep only text aliases."""
    companies = []
    for company in raw_companies:
        if not isinstance(company, dict):
            continue
        ticker, name = company.get("ticker"), company.get("name")
        if not isinstance(ticker, str) or not ticker.strip():
            continue
        if not isinstance(name, str) or not name.strip():
            continue
        aliases = company.get("aliases")
        if not isinstance(aliases, list):
            aliases = []
        companies.append({
            "ticker": ticker.strip(),
            "name": name.strip(),
            "aliases": [alias.strip() for alias in aliases if isinstance(alias, str) and alias.strip()],
        })
    return companies


def ask_llm_about_new_articles(article_rows: list[dict], companies: list[dict]) -> None:
    """LLM mode only: send each published article version that is not cached yet to the LLM,
    and cache the checked answer. A failed article is simply not cached: the rules cover it.
    Sending stops when LLM_TIME_BUDGET_SECONDS is used up, or when a rate limit cannot be waited
    out in time. The rules read the articles not sent; they are sent on a later ingest."""
    settings = llm_settings()
    if settings is None:
        return  # rules mode
    with db.open_database() as connection:
        cached = db.load_llm_findings(connection, settings.model)
    new_rows = [row for row in article_rows
                if row["status"] == "published" and (row["id"], row["version"]) not in cached]
    deadline = time.monotonic() + LLM_TIME_BUDGET_SECONDS
    asked = answered = 0
    for row in new_rows:
        if time.monotonic() > deadline:
            break
        asked += 1
        try:
            findings = analyze_with_llm(row, companies, settings, deadline)
        except OutOfTime as error:
            logger.warning("Article %s: %s; no more LLM calls in this ingest", row["id"], error)
            break
        if findings is not None:
            answered += 1
            with db.open_database() as connection:  # one short write per answer
                db.save_llm_findings(connection, row["id"], row["version"], settings.model,
                                     findings_to_json(findings))
    logger.info("LLM: %d new article version(s), %d sent, %d answer(s) passed the checks",
                len(new_rows), asked, answered)


def store_feed_data(raw_companies: list, raw_records: list) -> IngestResult:
    """Validate the raw feed data, write it, and rebuild the events, all in one transaction."""
    valid_records, rejected_ids = split_valid_and_rejected(raw_records)
    latest = pick_latest_versions(valid_records)
    article_rows = [to_article_row(record) for record in latest.values()]
    companies = clean_companies(raw_companies)
    ask_llm_about_new_articles(article_rows, companies)  # does nothing in rules mode
    with db.open_database() as connection:
        db.save_companies(connection, companies)
        db.save_articles(connection, article_rows)
        rebuild_events(connection)
    return IngestResult(stored=len(article_rows), rejected=rejected_ids)


def ingest_feed(feed_url: str) -> IngestResult:
    """Read the companies and every news page from the feed, then store them.
    Raises FeedError if the feed cannot be read even after retries."""
    base_url = resolve_feed_url(feed_url)
    with make_feed_client() as client:
        raw_companies = fetch_companies(client, base_url)
        raw_records = fetch_all_articles(client, base_url)
    return store_feed_data(raw_companies, raw_records)
