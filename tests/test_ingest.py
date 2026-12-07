"""Tests for validation, "highest version wins" and storage. No network: the raw feed
data is given directly to store_feed_data. Ids here are made up on purpose."""
import pytest

from app import db
from app.ingest import (
    find_problem,
    is_iso_8601,
    pick_latest_versions,
    store_feed_data,
)


def make_record(record_id: str = "a1", version: int = 1, **changes) -> dict:
    """A valid feed record; keyword arguments change or add fields."""
    record = {
        "id": record_id,
        "version": version,
        "status": "published",
        "headline": "Some headline",
        "body": "Some body text.",
        "source": "Test Wire",
        "published_at": "2026-11-02T09:30:00+05:30",
    }
    record.update(changes)
    return record


def dump_database() -> tuple[list[dict], list[dict]]:
    """Everything stored, for comparing the database before and after."""
    with db.open_database() as connection:
        return db.load_companies(connection), db.load_articles(connection)


COMPANIES = [{"ticker": "ACME", "name": "Acme Corp", "aliases": ["Acme"]}]


@pytest.mark.parametrize("value", [
    "2026-11-02T09:30:00+05:30",
    "2026-11-02T04:00:00Z",
    "2026-11-02",
])
def test_iso_dates_are_accepted(value: str) -> None:
    """Full date-times, the "Z" form and plain dates are all ISO 8601."""
    assert is_iso_8601(value)


@pytest.mark.parametrize("value", ["05/11/2026", "yesterday", "", None, 20261102])
def test_non_iso_dates_are_refused(value: object) -> None:
    """Other date formats, empty values and non-strings are not."""
    assert not is_iso_8601(value)


@pytest.mark.parametrize("record", [
    make_record(headline=""),
    make_record(headline="   "),
    make_record(body=""),
    {key: value for key, value in make_record().items() if key != "body"},
    {key: value for key, value in make_record().items() if key != "id"},
    make_record(id=""),
    make_record(published_at="05/11/2026"),
    make_record(published_at=None),
    "not even an object",
])
def test_invalid_records_have_a_problem(record: object) -> None:
    """Each broken record from the contract rules is caught."""
    assert find_problem(record) is not None


def test_valid_record_has_no_problem() -> None:
    """A complete record passes validation."""
    assert find_problem(make_record()) is None


def test_highest_version_wins_in_any_order() -> None:
    """The newer version wins even if it arrives first."""
    latest = pick_latest_versions([make_record("a1", 2, body="new"), make_record("a1", 1, body="old")])
    assert latest["a1"]["body"] == "new"


def test_rejected_ids_are_listed_once_and_sorted() -> None:
    """Invalid records are reported by id, once each, even if the feed repeats them."""
    records = [
        make_record("b2", headline=""),
        make_record("a1"),
        make_record("b1", published_at="05/11/2026"),
        make_record("b2", headline=""),  # repeated
    ]
    result = store_feed_data(COMPANIES, records)
    assert result.rejected == ["b1", "b2"]
    assert result.stored == 1


def test_only_newest_version_is_stored_and_duplicates_collapse() -> None:
    """One row per id, holding the highest version."""
    records = [make_record("a1", 1, body="old"), make_record("a1", 2, body="new"), make_record("a1", 2, body="new")]
    store_feed_data(COMPANIES, records)
    _, articles = dump_database()
    assert len(articles) == 1
    assert articles[0]["version"] == 2
    assert articles[0]["body"] == "new"


def test_withdrawn_status_is_stored() -> None:
    """A newer withdrawn version replaces the published one and keeps status 'withdrawn'."""
    store_feed_data(COMPANIES, [make_record("a1", 1), make_record("a1", 2, status="withdrawn")])
    _, articles = dump_database()
    assert articles[0]["status"] == "withdrawn"


def test_older_version_in_a_later_ingest_does_not_overwrite() -> None:
    """Highest version wins across ingests too, not only inside one."""
    store_feed_data(COMPANIES, [make_record("a1", 3, body="v3")])
    store_feed_data(COMPANIES, [make_record("a1", 2, body="v2")])
    _, articles = dump_database()
    assert articles[0]["body"] == "v3"


def test_ingesting_twice_gives_the_same_database() -> None:
    """Ingest is idempotent: same data in, same database and same answer out."""
    records = [make_record("a1"), make_record("a2", 2), make_record("a3", headline="")]
    first = store_feed_data(COMPANIES, records)
    before = dump_database()
    second = store_feed_data(COMPANIES, records)
    assert dump_database() == before
    assert first == second


def test_companies_are_stored_with_their_aliases() -> None:
    """Valid companies are stored; a company without a ticker is skipped."""
    raw = COMPANIES + [{"name": "No Ticker Ltd", "aliases": []}]
    store_feed_data(raw, [])
    companies, _ = dump_database()
    assert companies == [{"ticker": "ACME", "name": "Acme Corp", "aliases": ["Acme"]}]


def test_reset_deletes_everything() -> None:
    """After a reset no companies or articles are left."""
    store_feed_data(COMPANIES, [make_record("a1")])
    with db.open_database() as connection:
        db.delete_everything(connection)
    assert dump_database() == ([], [])
