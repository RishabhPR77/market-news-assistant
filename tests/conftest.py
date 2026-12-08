"""Shared test setup, used automatically by every test file."""
import pytest


@pytest.fixture(autouse=True)
def separate_database(tmp_path, monkeypatch) -> None:
    """Give every test its own empty database file, so tests never touch the real one
    or each other. Also make sure no Docker address rewriting is active, and that no real
    LLM key is used: tests run in rules mode unless a test sets a fake key itself."""
    monkeypatch.setenv("MARKET_NEWS_DB", str(tmp_path / "test.db"))
    for name in ["FEED_LOCALHOST_ALIAS", "GEMINI_API_KEY", "OPENAI_API_KEY", "LLM_MODEL"]:
        monkeypatch.delenv(name, raising=False)
