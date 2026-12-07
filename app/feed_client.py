"""HTTP client for the news feed: page-by-page reading plus retries for an unreliable server.

The feed may answer 429 (rate limit, with a Retry-After header), answer 500, respond
very slowly, or send cut-off JSON. Each request is tried up to MAX_ATTEMPTS times with
a growing pause in between. Only after that do we give up with a FeedError.
"""
import logging
import os
import time

import httpx

logger = logging.getLogger(__name__)

DEFAULT_API_KEY = "demo-key"  # the key given in API_CONTRACT.md; FEED_API_KEY overrides it
MAX_ATTEMPTS = 8
FIRST_TIMEOUT_SECONDS = 5.0
MAX_TIMEOUT_SECONDS = 30.0
FIRST_BACKOFF_SECONDS = 0.5
MAX_BACKOFF_SECONDS = 8.0
MAX_RETRY_AFTER_SECONDS = 30.0
MAX_PAGES = 1000  # safety stop, in case a broken feed keeps sending new cursors


class FeedError(Exception):
    """The feed could not be read, even after retrying."""


def resolve_feed_url(feed_url: str) -> str:
    """Return the feed address to actually call, without a trailing slash.

    Inside a Docker container "localhost" means the container itself, not the machine the
    caller meant. When FEED_LOCALHOST_ALIAS is set (docker-compose sets it to
    host.docker.internal), a localhost address is sent to that host instead.
    """
    feed_url = feed_url.strip().rstrip("/")
    alias = os.environ.get("FEED_LOCALHOST_ALIAS", "").strip()
    host = httpx.URL(feed_url).host
    if alias and host in ("localhost", "127.0.0.1"):
        return feed_url.replace(host, alias, 1)
    return feed_url


def make_feed_client() -> httpx.Client:
    """An HTTP client that sends the feed's API key with every request."""
    api_key = os.environ.get("FEED_API_KEY", DEFAULT_API_KEY)
    return httpx.Client(headers={"X-Api-Key": api_key})


def timeout_for_attempt(attempt: int) -> float:
    """How long to wait for an answer: 5 s at first, then 10, 20, 30 s.
    If the feed is slow every time, a later, more patient attempt still gets through."""
    return min(FIRST_TIMEOUT_SECONDS * 2**attempt, MAX_TIMEOUT_SECONDS)


def backoff_seconds(attempt: int) -> float:
    """Pause before trying again: 0.5 s, 1 s, 2 s, 4 s, then 8 s at most."""
    return min(FIRST_BACKOFF_SECONDS * 2**attempt, MAX_BACKOFF_SECONDS)


def retry_after_seconds(response: httpx.Response) -> float:
    """Seconds the server asked us to wait (Retry-After header). 1 s if missing or unreadable."""
    try:
        seconds = float(response.headers.get("Retry-After", "1"))
    except ValueError:
        return 1.0
    return min(max(seconds, 0.0), MAX_RETRY_AFTER_SECONDS)


def send_request(
    client: httpx.Client, url: str, params: dict | None, timeout: float
) -> httpx.Response | None:
    """Send one GET request. Returns None if it failed at the network level
    (timeout, connection refused, connection dropped)."""
    try:
        return client.get(url, params=params, timeout=timeout)
    except httpx.TransportError as error:
        logger.warning("Feed request to %s failed: %s", url, type(error).__name__)
        return None


def parse_json_object(response: httpx.Response) -> dict | None:
    """The response body as a JSON object, or None if the body is broken or not an object."""
    try:
        data = response.json()
    except ValueError:  # cut-off or invalid JSON
        return None
    return data if isinstance(data, dict) else None


def fetch_json_with_retries(client: httpx.Client, url: str, params: dict | None = None) -> dict:
    """GET a URL and return its JSON object. Retries on 429, 5xx, timeouts and broken JSON.
    Raises FeedError at once for other errors (401, 404...), where retrying cannot help."""
    for attempt in range(MAX_ATTEMPTS):
        response = send_request(client, url, params, timeout_for_attempt(attempt))
        wait = backoff_seconds(attempt)
        if response is None:
            problem = "network error or timeout"
        elif response.status_code == 429:
            problem = "rate limited (429)"
            wait = retry_after_seconds(response)
        elif response.status_code >= 500:
            problem = f"server error ({response.status_code})"
        elif response.status_code != 200:
            raise FeedError(f"Feed answered {response.status_code} for {url}")
        else:
            data = parse_json_object(response)
            if data is not None:
                return data
            problem = "broken JSON"
        logger.warning("Feed %s params=%s: %s, retrying in %.1f s", url, params, problem, wait)
        time.sleep(wait)
    raise FeedError(f"Feed still failing after {MAX_ATTEMPTS} attempts: {url}")


def fetch_companies(client: httpx.Client, feed_url: str) -> list:
    """The raw company records from GET /v1/companies."""
    data = fetch_json_with_retries(client, f"{feed_url}/v1/companies")
    companies = data.get("companies")
    return companies if isinstance(companies, list) else []


def fetch_all_articles(client: httpx.Client, feed_url: str) -> list:
    """Follow next_cursor from the first page to the last one and return every raw
    record exactly as received. Duplicates and invalid records are handled later."""
    records: list = []
    params: dict | None = None  # the first page has no cursor
    seen_cursors: set[str] = set()
    for _ in range(MAX_PAGES):
        page = fetch_json_with_retries(client, f"{feed_url}/v1/news", params)
        articles = page.get("articles")
        if isinstance(articles, list):
            records.extend(articles)
        next_cursor = page.get("next_cursor")
        if not next_cursor or str(next_cursor) in seen_cursors:
            return records  # last page (or a cursor we already read: stop, don't loop)
        seen_cursors.add(str(next_cursor))
        params = {"cursor": str(next_cursor)}
    raise FeedError(f"Feed returned more than {MAX_PAGES} pages")
