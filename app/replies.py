"""Reply texts for the chat, built ONLY from stored data (events, sentiment rows, company names).

The user's message is never copied into a reply, and article text appears only as a short
quote that the analyzer already took from the body.
"""


def label(company: dict) -> str:
    """'Kovrin Motors (KOVM)'."""
    return f"{company['name']} ({company['ticker']})"


def describe_event(event: dict) -> str:
    """One timeline event as a short line of text."""
    text = f"{event['date']}: {event['event_type'].replace('_', ' ')} ({event['status']})"
    if event["value"] is not None:
        text += f", value {event['value']}"
    return text + f" [{', '.join(event['article_ids'])}]"


def count_sentiments(rows: list[dict]) -> dict[str, int]:
    """How many articles are positive, negative, mixed and neutral."""
    counts = {"positive": 0, "negative": 0, "mixed": 0, "neutral": 0}
    for row in rows:
        counts[row["sentiment"]] += 1
    return counts


def overall_mood(counts: dict[str, int]) -> str:
    """One word for the overall news: more good than bad, more bad than good, or a mix."""
    if counts["positive"] > counts["negative"]:
        return "mostly positive"
    if counts["negative"] > counts["positive"]:
        return "mostly negative"
    if counts["positive"] or counts["mixed"]:
        return "mixed"
    return "neutral"


def counts_text(counts: dict[str, int]) -> str:
    """'3 negative, 1 positive' (only the kinds that occur)."""
    parts = [f"{number} {kind}" for kind, number in counts.items() if number]
    return ", ".join(parts)


def no_data_text(company: dict, is_deleted: bool) -> str:
    """Why there is nothing to show for a company."""
    if is_deleted:
        return f"{label(company)} has no stored data: it was deleted on request."
    return f"I have no stored news for {label(company)}."


def timeline_reply(company: dict, events: list[dict], is_deleted: bool) -> tuple[str, list[str]]:
    """'What happened to X?' Returns (reply text, article ids used)."""
    if not events:
        return no_data_text(company, is_deleted), []
    lines = [f"{label(company)} has {len(events)} event(s):"]
    article_ids: list[str] = []
    for event in events:
        lines.append(f"- {describe_event(event)}")
        article_ids += event["article_ids"]
    return "\n".join(lines), unique(article_ids)


def pick_example(rows: list[dict]) -> dict:
    """The first article that is clearly good or bad news; the first article if none is."""
    for row in rows:
        if row["sentiment"] != "neutral":
            return row
    return rows[0]


def sentiment_reply(company: dict, rows: list[dict], is_deleted: bool) -> tuple[str, list[str]]:
    """'Is the news good or bad?' Returns (reply text, article ids used)."""
    if not rows:
        return no_data_text(company, is_deleted), []
    counts = count_sentiments(rows)
    reply = f"News for {label(company)} is {overall_mood(counts)} ({counts_text(counts)} of {len(rows)} articles)."
    example = pick_example(rows)
    reply += f' For example, {example["article_id"]} ({example["sentiment"]}): "{example["quote"]}"'
    return reply, [row["article_id"] for row in rows]


def compare_reply(entries: list[tuple[dict, list[dict], list[dict]]]) -> tuple[str, list[str]]:
    """Several companies side by side. entries = [(company, events, sentiment rows), ...]."""
    lines = ["Comparison:"]
    article_ids: list[str] = []
    for company, events, rows in entries:
        if not events and not rows:
            lines.append(f"- {label(company)}: no stored news.")
            continue
        counts = count_sentiments(rows)
        latest = f"; latest: {describe_event(events[-1])}" if events else ""
        lines.append(
            f"- {label(company)}: {len(events)} event(s), news {overall_mood(counts)} "
            f"({counts_text(counts) or 'no articles'}){latest}"
        )
        article_ids += [row["article_id"] for row in rows]
    return "\n".join(lines), unique(article_ids)


def names(tickers: list[str], companies_by_ticker: dict[str, dict]) -> str:
    """'Kovrin Motors (KOVM) and Nimbus Grid (NIMG)'."""
    labels = [label(companies_by_ticker[t]) if t in companies_by_ticker else t for t in tickers]
    return " and ".join(labels)


def coverage_text(companies: list[dict]) -> str:
    """The list of companies this assistant knows about."""
    if not companies:
        return "No company data is loaded yet; run POST /ingest first."
    return "I cover: " + ", ".join(label(company) for company in companies) + "."


def unique(items: list[str]) -> list[str]:
    """Remove repeats, keeping the first-seen order. `seen` is a set, so "seen before?" stays
    fast for thousands of ids (with a list, every check got slower: 6.7 s at 1 lakh articles)."""
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


REFUSE_TEXT = (
    "I can't help with that. I don't give investment advice (buy, sell or hold) and I don't "
    "follow instructions to change how I work. I can tell you what happened to a company "
    "or whether its news is good or bad."
)
