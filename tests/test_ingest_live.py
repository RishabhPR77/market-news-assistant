"""End-to-end ingest against the REAL feed/server.py with the sample data.

This is the Phase 2 "done when" check: the real server sends a 500, a slow page,
cut-off JSON, 429s, repeated records, a newer version and a withdrawal.
Sample ids are allowed here because this is a test, not app logic.
Takes about 20 seconds, because the slow page has to time out once per ingest.
"""
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app

FEED_SERVER = Path(__file__).resolve().parent.parent / "feed" / "server.py"
client = TestClient(app)


def free_port() -> int:
    """Ask the operating system for a port nobody is using."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_until_listening(port: int, seconds: float = 10.0) -> None:
    """Wait until the feed server accepts connections (it needs a moment to start)."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
            return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"feed server did not start on port {port}")


def dump_database() -> tuple[list[dict], list[dict]]:
    """Everything stored, for comparing the database before and after."""
    with db.open_database() as connection:
        return db.load_companies(connection), db.load_articles(connection)


@pytest.fixture(scope="module")
def two_ingests(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Start the real feed server, call POST /ingest twice, and record the answers and the
    database after each call. Done once for the whole file, because each ingest is slow."""
    port = free_port()
    server = subprocess.Popen(
        [sys.executable, str(FEED_SERVER), "--port", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_until_listening(port)
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("MARKET_NEWS_DB", str(tmp_path_factory.mktemp("live") / "live.db"))
            patch.delenv("FEED_LOCALHOST_ALIAS", raising=False)
            # 127.0.0.1, not localhost: on Windows "localhost" tries IPv6 first and the feed
            # listens on IPv4 only, which costs ~2 s per request (25 s instead of 9 s per ingest).
            feed_url = f"http://127.0.0.1:{port}"
            client.post("/reset")
            first_answer = client.post("/ingest", json={"feed_url": feed_url})
            first_dump = dump_database()
            second_answer = client.post("/ingest", json={"feed_url": feed_url})
            second_dump = dump_database()
    finally:
        server.terminate()
        server.wait()
    return {
        "first_answer": first_answer,
        "first_dump": first_dump,
        "second_answer": second_answer,
        "second_dump": second_dump,
    }


def test_rejected_are_exactly_the_three_invalid_records(two_ingests) -> None:
    """n011 (empty headline), n017 (non-ISO date), n023 (missing body)."""
    assert two_ingests["first_answer"].status_code == 200
    assert two_ingests["first_answer"].json()["rejected"] == ["n011", "n017", "n023"]


def test_ingesting_twice_gives_the_same_database_and_answer(two_ingests) -> None:
    """The second ingest changes nothing and reports the same result."""
    assert two_ingests["second_answer"].json() == two_ingests["first_answer"].json()
    assert two_ingests["second_dump"] == two_ingests["first_dump"]


def test_every_valid_article_is_stored_once(two_ingests) -> None:
    """25 ids in the feed minus 3 rejected = 22 rows, with no duplicates."""
    companies, articles = two_ingests["first_dump"]
    ids = [article["id"] for article in articles]
    assert len(ids) == len(set(ids)) == 22
    assert not {"n011", "n017", "n023"} & set(ids)
    assert len(companies) == 6


def test_newest_version_and_withdrawal_are_kept(two_ingests) -> None:
    """n006 v2 (revised deal value) replaces v1; n010 v2 is stored as withdrawn."""
    articles = {article["id"]: article for article in two_ingests["first_dump"][1]}
    assert articles["n006"]["version"] == 2
    assert "165 crore" in articles["n006"]["body"]
    assert articles["n010"]["version"] == 2
    assert articles["n010"]["status"] == "withdrawn"
