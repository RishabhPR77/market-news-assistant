"""Optional bonus: real news from GDELT DOC 2.0 (https://www.gdeltproject.org). No API key.

Used ONLY when POST /ingest gets {"source": "gdelt", "companies": [...]}. Every other request
reads the feed exactly as before; this module does not change the feed path.

For each company we ask GDELT for recent English articles that mention its name. GDELT gives a
title but no article text, so the title becomes both headline and body. Each result is turned
into a record in the feed's article format, and the records then go through the SAME
validation, storage and analyzer as feed articles (store_feed_data in app/ingest.py).
"""
import hashlib
import json
import logging
import re
import time
from datetime import datetime, timezone

import httpx

from app.feed_client import FeedError
from app.ingest import IngestResult, clean_companies, store_feed_data

logger = logging.getLogger(__name__)

GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
SECONDS_BETWEEN_REQUESTS = 5  # GDELT's rate limit: at most one request every 5 seconds
MAX_ATTEMPTS = 3  # per company; we wait 5, 10, then 15 seconds before the attempts
TIMEOUT_SECONDS = 20
MAX_RECORDS = 25  # articles per company (GDELT allows up to 250)

# GDELT writes titles with spaces around punctuation, also inside numbers: "33 , 420 Units",
# "95 . 5 %". Our number rules would read 33 and 95. These patterns find the " , " or " . "
# between two digits. (?<=\d) means "right after a digit" and (?=...) "right before ...":
# the digits are not part of the match, so "1 , 20 , 000" is fixed in one pass.
# After a comma we need 2 or 3 digits, so a date like "Nov 23 , 2026" stays as it is.
SPLIT_THOUSANDS = re.compile(r"(?<=\d) , (?=\d{2,3}\b)")
SPLIT_DECIMAL = re.compile(r"(?<=\d) \. (?=\d)")


def is_gdelt_request(source: object, companies: object) -> bool:
    """True only for {"source": "gdelt", "companies": [at least one]}. Anything else reads the feed."""
    return source == "gdelt" and isinstance(companies, list) and len(companies) > 0


def make_gdelt_client() -> httpx.Client:
    """An HTTP client with a timeout on every request. Tests replace it with a fake server."""
    return httpx.Client(timeout=TIMEOUT_SECONDS)


def query_for(company: dict) -> str:
    """The GDELT search for one company: its exact name, in English-language articles only
    (our keyword rules are English and Hinglish). Quotes are removed from the name, because
    the name comes from the request and quotes would break the search."""
    name = company["name"].replace('"', "")
    return f'"{name}" sourcelang:english'


def get_json_with_retries(client: httpx.Client, params: dict) -> dict:
    """Ask GDELT once and return its JSON object, retrying on any error.
    We wait BEFORE every attempt (5 s, then 10 s, then 15 s), so this process never calls GDELT
    more than once every 5 seconds, and a failing call backs off. Raises FeedError at the end."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        time.sleep(SECONDS_BETWEEN_REQUESTS * attempt)
        try:
            response = client.get(GDELT_URL, params=params)
            response.raise_for_status()
            # strict=False: GDELT titles sometimes contain raw control characters.
            answer = json.loads(response.text, strict=False)
            if isinstance(answer, dict):
                return answer
            problem = "the answer is not a JSON object"
        except httpx.HTTPError as error:  # timeout, connection error, 429, 500, ...
            problem = f"{type(error).__name__}: {error}"
        except ValueError:  # GDELT sends some errors as plain text, e.g. "query too short"
            problem = f"not JSON: {response.text[:100]!r}"
        logger.warning("GDELT attempt %d of %d failed: %s", attempt, MAX_ATTEMPTS, problem)
    raise FeedError(f"GDELT still failing after {MAX_ATTEMPTS} attempts")


def seendate_to_iso(seendate: object) -> str:
    """GDELT's "20261201T093000Z" as ISO 8601: "2026-12-01T09:30:00+00:00".
    Anything unreadable becomes "", so the normal validation rejects that record."""
    try:
        moment = datetime.strptime(str(seendate), "%Y%m%dT%H%M%SZ")
    except ValueError:
        return ""
    return moment.replace(tzinfo=timezone.utc).isoformat()


def join_split_numbers(title: str) -> str:
    """Undo GDELT's spaces inside numbers: "33 , 420" -> "33,420", "95 . 5 %" -> "95.5 %"."""
    title = SPLIT_THOUSANDS.sub(",", title)
    return SPLIT_DECIMAL.sub(".", title)


def to_article(result: dict) -> dict:
    """One GDELT result as a record in the feed's article format."""
    url = str(result.get("url") or "")
    title = join_split_numbers(str(result.get("title") or "").strip())
    return {
        "id": "g" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:12],  # same URL = same id
        "version": 1,
        "status": "published",
        "headline": title,
        "body": title,  # GDELT gives no article text
        "source": str(result.get("domain") or ""),
        "published_at": seendate_to_iso(result.get("seendate")),
    }


def fetch_gdelt_records(client: httpx.Client, companies: list[dict]) -> list[dict]:
    """Ask GDELT about each company in turn and return every result as a feed-format record."""
    records: list[dict] = []
    for company in companies:
        params = {
            "query": query_for(company),
            "mode": "artlist",
            "format": "json",
            "maxrecords": MAX_RECORDS,
            "sort": "datedesc",
        }
        answer = get_json_with_retries(client, params)
        results = answer.get("articles") or []  # GDELT answers {} when nothing matches
        logger.info("GDELT: %d result(s) for %s", len(results), company["name"])
        records += [to_article(result) for result in results if isinstance(result, dict)]
    return records


def ingest_from_gdelt(raw_companies: list) -> IngestResult:
    """POST /ingest with "source": "gdelt": fetch real news for the given companies and store
    it exactly like feed articles. Raises FeedError if GDELT keeps failing."""
    companies = clean_companies(raw_companies)
    with make_gdelt_client() as client:
        records = fetch_gdelt_records(client, companies)
    return store_feed_data(companies, records)
