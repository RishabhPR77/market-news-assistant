"""Evaluation runner. From the project folder run:
    python eval/run_eval.py               rules mode (default): writes eval/results.md
    python eval/run_eval.py --mode llm    LLM mode: writes eval/results_llm.md. Needs a key in
                                          the environment or in .env (see .env.example).

It loads eval/eval_feed.json (our own made-up companies and articles, NOT the sample feed)
into a fresh temporary database, then checks four things:
1. ingest: exactly the invalid records are rejected,
2. article cases: the analyzer's facts for one article at a time,
3. timeline cases: GET timeline / sentiment after all articles are merged,
4. chat cases: whole conversations through POST /chat (each message is one case).
It prints a summary and writes the results file. In LLM mode the article cases use the LLM's
checked answer for each article (or the rules where it failed), exactly like the service does.
"""
import argparse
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

from app import db, ingest  # noqa: E402
from app.events import facts_for  # noqa: E402
from app.ingest import store_feed_data  # noqa: E402
from app.llm import describe_mode, llm_settings  # noqa: E402
from app.main import app  # noqa: E402

KEY_NAMES = ["GEMINI_API_KEY", "OPENAI_API_KEY", "LLM_MODEL"]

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


def load_env_file(path: Path) -> None:
    """Copy KEY=value lines from a .env file into the environment (keys already set win).
    A tiny stand-in for python-dotenv, so no extra dependency is needed. Values are never printed."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if value and key not in os.environ:
            os.environ[key] = value


def choose_mode(mode: str) -> None:
    """Rules mode: remove any LLM key from this process. LLM mode: read .env, insist on a key."""
    if mode == "rules":
        for name in KEY_NAMES:
            os.environ.pop(name, None)
        return
    load_env_file(EVAL_DIR.parent / ".env")
    if llm_settings() is None:
        raise SystemExit("LLM mode needs GEMINI_API_KEY or OPENAI_API_KEY (in the environment or .env).")
    # The service gives the LLM 60 s per ingest. The eval measures how well the LLM reads, so it
    # waits out free-tier rate limits instead of letting the rules read the rest.
    ingest.LLM_TIME_BUDGET_SECONDS = 600


def check_ingest(feed: dict, expected_rejected: list[str]) -> CaseResult:
    """Store the eval feed (the same code path as POST /ingest) and check the rejected ids."""
    result = CaseResult("ingest", "invalid records are rejected")
    ingest_result = store_feed_data(feed["companies"], feed["articles"])
    compare(result.problems, "rejected", sorted(expected_rejected), sorted(ingest_result.rejected))
    return result


def check_article_case(
    case: dict, articles: dict[str, dict], companies: list[dict], llm_findings: dict
) -> CaseResult:
    """Compare one article's facts (LLM answer or rules, as the service would use) with the case:
    companies, sentiment, events and quote."""
    result = CaseResult("article", f"{case['article_id']}: {case['name']}", note=case.get("note", ""))
    article = articles[case["article_id"]]
    findings = {finding.ticker: finding for finding in facts_for(article, companies, llm_findings)}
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


def run_all() -> tuple[list[CaseResult], list[float], dict]:
    """Run every part in order (chat last, because its delete cases change the data).
    Also returns facts about the run: ingest time and how many articles the LLM read."""
    feed = load_json("eval_feed.json")
    article_file = load_json("article_cases.json")
    client = TestClient(app)
    client.post("/reset")

    started = time.perf_counter()
    results = [check_ingest(feed, article_file["expected_rejected"])]
    ingest_seconds = time.perf_counter() - started
    settings = llm_settings()
    with db.open_database() as connection:
        companies = db.load_companies(connection)
        articles = {article["id"]: article for article in db.load_articles(connection)}
        llm_findings = db.load_llm_findings(connection, settings.model) if settings else {}
    published = [a for a in articles.values() if a["status"] == "published"]
    read_by_llm = [a for a in published if (a["id"], a["version"]) in llm_findings]
    run_info = {"ingest_seconds": ingest_seconds, "published": len(published), "read_by_llm": len(read_by_llm)}
    for case in article_file["article_cases"]:
        results.append(check_article_case(case, articles, companies, llm_findings))
    for case in article_file["timeline_cases"]:
        results.append(check_timeline_case(case, client))

    latencies: list[float] = []
    for number, case in enumerate(load_json("chat_cases.json"), start=1):
        results.extend(check_chat_case(case, number, client, latencies))
    return results, latencies, run_info


def summary_rows(results: list[CaseResult]) -> list[tuple[str, int, int]]:
    """(part, passed, total) for each part, in a fixed order."""
    rows = []
    for part in ["ingest", "article", "timeline", "chat"]:
        own = [result for result in results if result.part == part]
        rows.append((part, sum(result.passed for result in own), len(own)))
    return rows


def write_results(results: list[CaseResult], latencies: list[float], run_info: dict, mode: str) -> Path:
    """Write the results file for this mode and return its path."""
    part_titles = {
        "ingest": "Ingest (rejected ids)",
        "article": "Article cases (analyzer, one article at a time)",
        "timeline": "Timeline cases (endpoints, after merging)",
        "chat": "Chat messages",
    }
    lines = [
        "# Evaluation results",
        "",
        f"Generated by `python eval/run_eval.py --mode {mode}` on {date.today().isoformat()}.",
        "",
        f"Mode: **{describe_mode()}**.",
        "",
        "Data: `eval/eval_feed.json`, written by us for this evaluation (made-up companies and "
        "articles). It is NOT the sample feed, so these cases test the service on news it was not "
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
    lines.append("")
    if mode == "llm":
        lines.append(f"Articles read by the LLM: {run_info['read_by_llm']} of {run_info['published']} "
                     "published (for the others a check or the call failed, so the rules read them).")
    lines += [
        f"Ingest with analysis: {run_info['ingest_seconds']:.1f} s.",
        "",
        f"Chat latency (in-process, no network): average {average_ms:.1f} ms, slowest "
        f"{1000 * max(latencies):.1f} ms per message. The chat never calls the LLM, so a chat "
        "message costs 0 in both modes.",
        "",
        "## Failures",
        "",
    ]
    if mode == "llm":
        lines += ["In LLM mode the 'Why' notes are shown only for chat cases: they explain the rules, "
                  "and the chat uses the rules in both modes.", ""]
    failures = [result for result in results if not result.passed]
    if not failures:
        lines.append("None.")
    for result in failures:
        lines.append(f"- **{result.part}: {result.name}**")
        for problem in result.problems:
            lines.append(f"  - {problem}")
        if result.note and (mode == "rules" or result.part == "chat"):
            lines.append(f"  - Why: {result.note}")
    lines += ["", "## All cases", "", "| Part | Case | Result |", "|---|---|---|"]
    for result in results:
        name = result.name.replace("|", "\\|")
        lines.append(f"| {result.part} | {name} | {'pass' if result.passed else 'FAIL'} |")
    results_path = EVAL_DIR / ("results.md" if mode == "rules" else "results_llm.md")
    results_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return results_path


def main() -> None:
    """Run the evaluation in the chosen mode, print the summary and failures, write the results."""
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles cannot print "₹" otherwise
    parser = argparse.ArgumentParser(description="Run the evaluation set.")
    parser.add_argument("--mode", choices=["rules", "llm"], default="rules")
    mode = parser.parse_args().mode
    choose_mode(mode)
    print(f"Mode: {describe_mode()}")
    results, latencies, run_info = run_all()
    results_path = write_results(results, latencies, run_info, mode)
    for part, passed, total in summary_rows(results):
        print(f"{part:9} {passed:3} / {total}")
    for result in results:
        if not result.passed:
            print(f"FAIL {result.part}: {result.name}")
            for problem in result.problems:
                print(f"     {problem}")
    print(f"\nWrote {results_path}")


if __name__ == "__main__":
    main()
