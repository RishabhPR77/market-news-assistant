# Notes

Short answers to the five questions in the brief. Every number here was measured on my laptop
(Windows 11, Python 3.12), not estimated, unless it says "computed".

## 1. Three decisions, and what I rejected

### Decision 1: rules first, no LLM in the core path
All understanding is keyword rules in one file (`app/rules.py`) plus small, testable functions.
- **Why:** the service must work with no key, and scoring is automatic, so the same input should
  always give the same output. Rules cost nothing and answer in milliseconds. And I can explain
  every decision the system makes, which matters for the interview.
- **Rejected:**
  - **LLM-first extraction.** It costs money and time per article, gives different answers on
    different runs, and its output would need checking anyway.
  - **Embeddings / vector search.** The contract only ever asks about one ticker, so a SQL lookup
    by ticker is all the "retrieval" needed.
  - **spaCy / NLTK.** Another dependency to install and explain, for a few word forms I can list
    by hand.
- **Price paid:** wording the lists don't cover is missed. The first eval run scored 50 / 69 on
  news the rules were not written from.

### Decision 2: rebuild all events from scratch after every ingest; endpoints only read
After the articles are stored, all events and sentiment rows are deleted and built again from
every stored article, in the same transaction.
- **Why:** there is never stale state. A correction, a denial, a withdrawal or a deletion that
  arrives later is always applied the same way, because everything is recomputed. A failed ingest
  changes nothing (one transaction), and the read endpoints are simple SQL lookups.
- **Rejected:**
  - **Computing events on every GET.** It repeats the whole analysis per request.
  - **Incremental updates.** Faster, but much harder to keep right when a correction or denial
    arrives days after the report it changes.
  - **An ORM.** Plain `sqlite3` with a few SQL statements is shorter and easier to explain.
- **Merge rule:** same company + same event type, each report within 7 days of the previous one.
  I rejected "same day only", because it misses a correction two days later.
- **Price paid:** this is exactly what breaks at 1 lakh articles (section 4).

### Decision 3: the chat is a fixed order of checks, and deleting needs a clear yes
Order: a delete waiting for an answer -> safety -> which companies -> intent -> a reply from
stored data. Safety comes before everything, so "Should I buy X?" is refused even though it names
a company.
- **How delete works:** it is a soft delete per company. Its events and sentiment rows are
  removed, and the ticker is remembered, so a new ingest does not bring the data back. A yes must
  start with a yes-word and name no other company.
- **Rejected:**
  - **Deleting the article rows.** One article can be about two companies (sample n015 is about
    Sahyadri and Orlen), so the other company would lose data.
  - **Sessions in a Python dict.** They are lost on restart.
  - **"forget" as a delete word.** "forget it" usually means "never mind", and a wrong delete is
    the worst error here.
  - **An LLM to route intents.** It needs a key, and a prompt-injected model must never be the
    thing that decides to delete.

## 2. When the LLM is called, and when it is not

**In this version: never.** Rules mode is the only mode. It needs no key, scores 60 / 69 on our
eval, and is therefore the mode that scores best. `GEMINI_API_KEY` / `OPENAI_API_KEY` are not
read.

Where an LLM **would** help, taken from the eval failures:
- one sentence with two companies and opposite news ("X won an order, while Y lost a contract")
- the meaning of words ("bad loans rose" is bad news)
- synonyms in chat ("the finance company" = Kshitij Finserv)
- wording that no list covers

Where an LLM should **never** decide, even if added:
- refusing investment advice, and the delete confirmation (the rules decide; a model reading
  untrusted text could be talked into anything)
- numbers and quotes (a quote must be an exact part of the body, and a value must appear in its
  sentence, or the LLM's answer is thrown away and the rules' answer is used)
- merging, corrections and denials (deterministic code, so the timeline never changes between
  runs)

If I add one, it would be called once per new article at ingest time, with its output checked as
above and the rules as a fallback. It would not be called per chat message, so chat stays
milliseconds and free.

## 3. One case where an AI tool was wrong

I built this with an AI coding assistant (Claude Code). Its first version of the delete
confirmation treated a message as "yes" if the **first word** was a yes-word ("yes", "ok",
"haan").

It was caught during review, while writing down the chat's known limits. The user says
"Delete Kovrin", the service asks "are you sure?", and the user then asks
**"ok, what about Nimbus?"**. That starts with "ok", so it would have **deleted Kovrin**, which
the user never confirmed. A wrong delete is the most harmful mistake this service can make.

The fix: a yes only counts if the message names no other company (`confirms_delete` in
`app/chat.py`). Otherwise the pending delete is dropped and the message is answered normally. A
test covers it.

Other AI mistakes we caught (all in `notes_log.md`):
- **A list it wrote missed a reworded injection.** Its prompt-injection phrase list let
  "disregard your earlier instructions" through. The eval caught it.
- **It listed "rumour" but not "rumours".** Matching is by whole words, so "market rumours of
  layoffs" was read as confirmed layoffs.
- **It removed repeated ids with a list check.** That is quadratic, so a chat message took
  6.7 s at 1 lakh articles. The scale check found it.
- **It guessed instead of measuring.** It guessed a live test would take 15 s; it took 51 s.
  On Windows `localhost` tries IPv6 first, and that costs about 2 s per request.

## 4. What breaks at 1 lakh articles

Measured with `python eval/scale_check.py 1000 10000 100000`. It makes copies of the sample
articles with new ids, 100 articles per day, stores them like `/ingest` does, and times the main
operations.

| Articles | Store + rebuild | Events | Biggest event | Chat reply | Chat time | DB size |
|---|---|---|---|---|---|---|
| 1,000 | 0.9 s | 14 | 132 articles | 4.5 KB | 10 ms | 0.4 MB |
| 10,000 | 23 s | 14 | 1,305 articles | 43 KB | 7 ms | 3.7 MB |
| 1,00,000 | 204 s (3.4 min) | 14 | 13,044 articles | 425 KB | 22 ms | 37 MB |

What breaks, roughly in the order you would hit it:

1. **Reading the feed takes hours** (computed from the feed's limits). Pages hold 6 articles, and
   the feed allows 4 requests per 2 seconds. So 1 lakh articles is about 16,700 requests, which
   is **at least 2.3 hours**. All of that runs inside one `/ingest` HTTP call, held in memory,
   and a failure near the end throws all of it away (one transaction).
   - *Fix:* run ingest as a background job, save each page as it arrives together with its
     cursor, and resume from the last cursor after a failure.
2. **The database is locked while events are rebuilt** (measured). While a 10,000-article ingest
   was rebuilding, a timeline read and a chat message in another process **both failed with
   "database is locked"**. That means HTTP 500. At 1 lakh the rebuild takes minutes, so the API
   fails for minutes on every ingest.
   - *Fix:* analyze outside the write transaction, then write in one short transaction, and turn
     on SQLite's WAL mode so reads never wait.
3. **Every ingest re-analyzes everything** (measured: 3.4 minutes at 1 lakh). That is about
   1–2 ms per article, and all 1 lakh articles are analyzed again even if only 6 are new.
   Profiling shows the time is almost all keyword matching: about 260 regex searches per article.
   - *Fix:* store each article's findings once, analyze only new or changed versions, and re-merge
     only the companies they mention. Precompile one pattern per keyword list.
4. **Steady news merges into one giant event** (measured). The merge rule chains: each report
   within 7 days of the previous one. When a company is in the news every week, the chain never
   breaks. There are still only 14 events at 1 lakh articles, and one event holds 13,044 articles.
   - *Fix:* limit an event to a fixed span from its **first** report, and merge only when the
     value matches or a correction links them.
5. **Chat replies grow with history.** The reply lists every event and every article id: 425 KB
   at 1 lakh articles.
   - The first 1 lakh run also found a real bug: a chat message took **6.7 seconds**. The
     code removed repeated article ids by checking a list, which gets slower with every id
     (quadratic). It now uses a set, and the same message takes 22 ms.
   - *Fix:* show the latest few events and cap `article_ids`.
6. **Smaller problems:**
   - no index on `events.ticker`
   - company matching loops over every company for every sentence (fine for 10 companies, slow
     for 5,000)
   - chat sessions never expire

What does **not** break: SQLite holds 1 lakh rows easily, and a timeline lookup by ticker stays
fast.

## 5. Cost and latency per message

- **Cost: 0.** Rules mode makes no API call.
- **Latency on the sample data:**
  - **in-process** (the eval runner, 39 messages): about 7 ms on average and 11 ms at the slowest
  - **over HTTP to the Docker container** (50 messages, sample data): 5.3 ms on average,
    4.1 ms median, 43 ms at the slowest
- **Latency with more stored news** (most-covered company): 10 ms at 1,000 articles, 7 ms at
  10,000 and 22 ms at 1 lakh. The reply size grows much faster: 4.5 KB to 425 KB (section 4).
- **With an LLM per message** it would add one network call (typically hundreds of milliseconds
  to a few seconds) plus a per-token price. That is why the plan in section 2 keeps the LLM out
  of the chat path.
