"""The event builder: merges what single articles say into one timeline per company.

It is rebuilt FROM SCRATCH after every ingest, so there is no old state to get wrong.

Rules:
- Withdrawn articles are skipped completely: they support no event and get no sentiment row.
- Findings for the same company and event type whose dates are close together (each within
  MERGE_WINDOW_DAYS of the previous one) are ONE real-world event. That is how syndicated
  copies and follow-up reports (corrections, denials) join the original story.
- Status: the latest finding that is not a rumour decides (a denial turns a rumour into
  "denied", a later confirmation turns it into "confirmed"). Only rumours = "rumour".
- Value: the latest correction's number if there is one, otherwise the latest number reported.
- Date: the day the event was first reported.

The facts of each article come from the LLM's cached, checked answer when LLM mode is on and
one exists for that exact article version, and from the rules otherwise (see facts_for).
"""
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from app import db
from app.analyzer import CompanyFinding, EventFinding, analyze_article
from app.llm import findings_from_json, llm_settings

MERGE_WINDOW_DAYS = 7


@dataclass
class Report:
    """One article's finding about one event of one company."""

    ticker: str
    article_id: str
    published: datetime
    finding: EventFinding


def parse_time(published_at: str) -> datetime:
    """The publish time as a timezone-aware datetime. A time without a zone counts as UTC,
    so dates with and without a zone can still be compared."""
    moment = datetime.fromisoformat(published_at)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def group_reports(reports: list[Report]) -> list[list[Report]]:
    """Split one company's reports of one event type into real-world events, by date.
    A report more than MERGE_WINDOW_DAYS after the previous one starts a new event."""
    ordered = sorted(reports, key=lambda report: (report.published, report.article_id))
    groups: list[list[Report]] = []
    for report in ordered:
        if groups:
            days_apart = (report.published.date() - groups[-1][-1].published.date()).days
            if days_apart <= MERGE_WINDOW_DAYS:
                groups[-1].append(report)
                continue
        groups.append([report])
    return groups


def merged_status(group: list[Report]) -> str:
    """The latest report that is not a rumour decides; if all are rumours, it is a rumour."""
    decided = [report for report in group if report.finding.status != "rumour"]
    return decided[-1].finding.status if decided else "rumour"


def merged_value(group: list[Report]) -> int | float | None:
    """The latest corrected figure; without a correction, the latest figure reported."""
    corrections = [r for r in group if r.finding.is_correction and r.finding.value is not None]
    if corrections:
        return corrections[-1].finding.value
    with_value = [r for r in group if r.finding.value is not None]
    return with_value[-1].finding.value if with_value else None


def merge_group(group: list[Report]) -> dict:
    """Turn one group of reports (already in date order) into one timeline event."""
    article_ids: list[str] = []
    for report in group:
        if report.article_id not in article_ids:
            article_ids.append(report.article_id)
    return {
        "ticker": group[0].ticker,
        "event_type": group[0].finding.event_type,
        "status": merged_status(group),
        "value": merged_value(group),
        "date": group[0].published.date().isoformat(),
        "article_ids": article_ids,
    }


def facts_for(
    article: dict, companies: list[dict], llm_findings: dict[tuple[str, int], list[dict]]
) -> list[CompanyFinding]:
    """The LLM's checked findings for this exact article version if we have them, else the rules'."""
    stored = llm_findings.get((article["id"], article.get("version")))
    if stored is not None:
        return findings_from_json(stored)
    return analyze_article(article, companies)


def build_events_and_sentiments(
    articles: list[dict],
    companies: list[dict],
    deleted_tickers: set[str] | None = None,
    llm_findings: dict[tuple[str, int], list[dict]] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Analyze every published article and return (timeline events, sentiment rows).
    Companies in deleted_tickers (deleted by a user through chat) get nothing.
    llm_findings: cached LLM answers by (article id, version); empty in rules mode."""
    deleted_tickers = deleted_tickers or set()
    llm_findings = llm_findings or {}
    reports_by_key: dict[tuple[str, str], list[Report]] = {}
    sentiments: list[dict] = []
    for article in articles:
        if article["status"] == "withdrawn":
            continue  # a withdrawn article never supports an event
        published = parse_time(article["published_at"])
        for finding in facts_for(article, companies, llm_findings):
            if finding.ticker in deleted_tickers:
                continue
            sentiments.append({
                "ticker": finding.ticker,
                "article_id": article["id"],
                "sentiment": finding.sentiment,
                "quote": finding.quote,
                # stored in UTC so that sorting the text sorts by time
                "published_at": published.astimezone(timezone.utc).isoformat(),
            })
            for event in finding.events:
                key = (finding.ticker, event.event_type)
                reports_by_key.setdefault(key, []).append(
                    Report(finding.ticker, article["id"], published, event)
                )

    events = []
    for reports in reports_by_key.values():
        for group in group_reports(reports):
            events.append(merge_group(group))
    return events, sentiments


def rebuild_events(connection: sqlite3.Connection) -> None:
    """Recompute all events and sentiment rows from the stored articles and save them."""
    settings = llm_settings()
    llm_findings = db.load_llm_findings(connection, settings.model) if settings else {}
    events, sentiments = build_events_and_sentiments(
        db.load_articles(connection),
        db.load_companies(connection),
        db.load_deleted_tickers(connection),
        llm_findings,
    )
    db.replace_events_and_sentiments(connection, events, sentiments)
