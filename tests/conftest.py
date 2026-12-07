"""Shared test setup, used automatically by every test file."""
import pytest


@pytest.fixture(autouse=True)
def separate_database(tmp_path, monkeypatch) -> None:
    """Give every test its own empty database file, so tests never touch the real one
    or each other. Also make sure no Docker address rewriting is active."""
    monkeypatch.setenv("MARKET_NEWS_DB", str(tmp_path / "test.db"))
    monkeypatch.delenv("FEED_LOCALHOST_ALIAS", raising=False)
