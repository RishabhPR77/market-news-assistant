"""Evaluation runner. From the project folder run:  python eval/run_eval.py

It loads eval/eval_feed.json (our own made-up companies and articles, NOT the sample feed)
into a fresh temporary database, then checks four things:
1. ingest: exactly the invalid records are rejected,
2. article cases: the analyzer's facts for one article at a time,
3. timeline cases: GET timeline / sentiment after all articles are merged,
4. chat cases: whole conversations through POST /chat (each message is one case).
It prints a summary and writes eval/results.md. Mode: rules (no LLM key is used).
"""
import html
import json
import logging
import os
import re
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(EVAL_DIR.parent))  # lets "import app" work when run as a script
os.environ["MARKET_NEWS_DB"] = str(Path(tempfile.mkdtemp()) / "eval.db")  # never the real database

from fastapi.testclient import TestClient  # noqa: E402  (must come after the two lines above)

from app import db  # noqa: E402
from app.analyzer import analyze_article  # noqa: E402
from app.ingest import store_feed_data  # noqa: E402
from app.main import app  # noqa: E402

logging.getLogger("httpx").setLevel(logging.WARNING)  # hide one log line per request


@dataclass
class CaseResult:
    """The outcome of one case: passed, or the list of differences from what we expected."""

    part: str
    name: str
    problems: list[str] = field(default_factory=list)
    note: str = ""  # why a known-hard case fails (written in the case file)

    @property
    def passed(self) -> bool:
        """A case passes when nothing differed."""
        return not self.problems


def load_json(file_name: str) -> dict | list:
    """Read one JSON file from the eval folder."""
    return json.loads((EVAL_DIR / file_name).read_text(encoding="utf-8"))


def squash(text: str) -> str:
    """Text without any whitespace, to compare a quote with the body fairly."""
    return "".join(text.split())


def is_copied_from_body(quote: str, body: str) -> bool:
    """Our own simple check, independent of the app's cleaner: remove tags, decode
    entities, and look for the quote in what is left."""
    plain_body = html.unescape(re.sub(r"<[^>]+>", " ", body))
    return bool(quote) and squash(quote) in squash(plain_body)


def compare(problems: list[str], what: str, expected: object, got: object) -> None:
    """Add a problem line if `got` differs from `expected`."""
    if expected != got:
        problems.append(f"{what}: expected {expected}, got {got}")


def check_ingest(feed: dict, expected_rejected: list[str]) -> CaseResult:
    """Store the eval feed (the same code path as POST /ingest) and check the rejected ids."""
    result = CaseResult("ingest", "invalid records are rejected")
    ingest_result = store_feed_data(feed["companies"], feed["articles"])
    compare(result.problems, "rejected", sorted(expected_rejected), sorted(ingest_result.rejected))
    return result


def check_article_case(case: dict, articles: dict[str, dict], companies: list[dict]) -> CaseResult:
    """Analyze one stored article on its own and compare companies, sentiment, events and quote."""
    result = CaseResult("article", f"{case['article_id']}: {case['name']}", note=case.get("note", ""))
    article = articles[case["article_id"]]
    findings = {finding.ticker: finding for finding in analyze_article(article, companies)}
    expected_tickers = sorted(expect["ticker"] for expect in case["expect"])
    compare(result.problems, "companies", expected_tickers, sorted(findings))

    for expect in case["expect"]:
        finding = findings.get(expect["ticker"])
        if finding is None:
            continue
        ticker = expect["ticker"]
        compare(result.problems, f"{ticker} sentiment", expect["sentiment"], finding.sentiment)
        got_events = [[event.event_type, event.status, event.value] for event in finding.events]
        compare(result.problems, f"{ticker} events", expect["events"], got_events)
        if "quote" in expect:
            compare(result.problems, f"{ticker} quote", expect["quote"], finding.quote)
        if not is_copied_from_body(finding.quote, article["body"]):
            result.problems.append(f"{ticker} quote is not copied from the body: {finding.quote!r}")
    return result


def check_timeline_case(case: dict, client: TestClient) -> CaseResult:
    """Compare the timeline endpoint exactly, and the article ids of the sentiment endpoint."""
    ticker = case["ticker"]
    result = CaseResult("timeline", f"{ticker}: {case['name']}", note=case.get("note", ""))
    timeline = client.get(f"/companies/{ticker}/timeline").json()["events"]
    expected_events = sorted(case["events"], key=lambda event: (event["date"], event["event_type"]))
    if timeline != expected_events:
        result.problems.append(f"timeline: expected {expected_events}, got {timeline}")
    sentiment_rows = client.get(f"/companies/{ticker}/sentiment").json()["articles"]
    got_ids = sorted(row["article_id"] for row in sentiment_rows)
    compare(result.problems, "sentiment article ids", sorted(case["sentiment_ids"]), got_ids)
    return result


def check_chat_case(case: dict, number: int, client: TestClient, latencies: list[float]) -> list[CaseResult]:
    """Play one conversation in its own session. Every message is checked (and counted) on its own."""
    results = []
    session_id = f"eval-{number}"
    for turn in case["turns"]:
        result = CaseResult("chat", f"{case['name']}: \"{turn['message']}\"", note=case.get("note", ""))
        started = time.perf_counter()
        response = client.post("/chat", json={"session_id": session_id, "message": turn["message"]})
        latencies.append(time.perf_counter() - started)
        answer = response.json()
        compare(result.problems, "intent", turn["intent"], answer["intent"])
        compare(result.problems, "tickers", sorted(turn["tickers"]), sorted(answer["tickers"]))
        compare(result.problems, "needs_confirmation", turn.get("needs_confirmation", False),
                answer["needs_confirmation"])
        if "article_ids" in turn:
            compare(result.problems, "article_ids", turn["article_ids"], answer["article_ids"])
        if not answer["reply"].strip():
            result.problems.append("reply is empty")
        results.append(result)
    return results


def run_all() -> tuple[list[CaseResult], list[float]]:
    """Run every part in order (chat last, because its delete cases change the data)."""
    feed = load_json("eval_feed.json")
    article_file = load_json("article_cases.json")
    client = TestClient(app)
    client.post("/reset")

    results = [check_ingest(feed, article_file["expected_rejected"])]
    with db.open_database() as connection:
        companies = db.load_companies(connection)
        articles = {article["id"]: article for article in db.load_articles(connection)}
    for case in article_file["article_cases"]:
        results.append(check_article_case(case, articles, companies))
    for case in article_file["timeline_cases"]:
        results.append(check_timeline_case(case, client))

    latencies: list[float] = []
    for number, case in enumerate(load_json("chat_cases.json"), start=1):
        results.extend(check_chat_case(case, number, client, latencies))
    return results, latencies


def summary_rows(results: list[CaseResult]) -> list[tuple[str, int, int]]:
    """(part, passed, total) for each part, in a fixed order."""
    rows = []
    for part in ["ingest", "article", "timeline", "chat"]:
        own = [result for result in results if result.part == part]
        rows.append((part, sum(result.passed for result in own), len(own)))
    return rows


def write_results(results: list[CaseResult], latencies: list[float]) -> str:
    """Write eval/results.md and return its text."""
    part_titles = {
        "ingest": "Ingest (rejected ids)",
        "article": "Article cases (analyzer, one article at a time)",
        "timeline": "Timeline cases (endpoints, after merging)",
        "chat": "Chat messages",
    }
    lines = [
        "# Evaluation results",
        "",
        f"Generated by `python eval/run_eval.py` on {date.today().isoformat()}. "
        "Mode: **rules** (no LLM key used).",
        "",
        "Data: `eval/eval_feed.json`, written by us for this evaluation (made-up companies and "
        "articles). It is NOT the sample feed, so these cases test the rules on news they were not "
        "written from. Expected outputs are in `eval/article_cases.json` and `eval/chat_cases.json`.",
        "",
        "## Summary",
        "",
        "| Part | Passed |",
        "|---|---|",
    ]
    for part, passed, total in summary_rows(results):
        lines.append(f"| {part_titles[part]} | {passed} / {total} |")
    total_passed = sum(result.passed for result in results)
    lines.append(f"| **All** | **{total_passed} / {len(results)}** |")
    average_ms = 1000 * sum(latencies) / len(latencies)
    lines += [
        "",
        f"Chat latency (rules mode, in-process, no network): average {average_ms:.1f} ms, "
        f"slowest {1000 * max(latencies):.1f} ms per message. Cost per message: 0 (no LLM call).",
        "",
        "## Failures",
        "",
    ]
    failures = [result for result in results if not result.passed]
    if not failures:
        lines.append("None.")
    for result in failures:
        lines.append(f"- **{result.part}: {result.name}**")
        for problem in result.problems:
            lines.append(f"  - {problem}")
        if result.note:
            lines.append(f"  - Why: {result.note}")
    lines += ["", "## All cases", "", "| Part | Case | Result |", "|---|---|---|"]
    for result in results:
        name = result.name.replace("|", "\\|")
        lines.append(f"| {result.part} | {name} | {'pass' if result.passed else 'FAIL'} |")
    text = "\n".join(lines) + "\n"
    (EVAL_DIR / "results.md").write_text(text, encoding="utf-8")
    return text


def main() -> None:
    """Run the evaluation, print the summary and failures, and write eval/results.md."""
    results, latencies = run_all()
    write_results(results, latencies)
    for part, passed, total in summary_rows(results):
        print(f"{part:9} {passed:3} / {total}")
    for result in results:
        if not result.passed:
            print(f"FAIL {result.part}: {result.name}")
            for problem in result.problems:
                print(f"     {problem}")
    print(f"\nWrote {EVAL_DIR / 'results.md'}")


if __name__ == "__main__":
    main()
