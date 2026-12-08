# Market News Assistant

[![Tests](https://github.com/RishabhPR77/market-news-assistant/actions/workflows/tests.yml/badge.svg)](https://github.com/RishabhPR77/market-news-assistant/actions/workflows/tests.yml)

## For reviewers

One command runs the sample feed (port 9000) and the service (port 8000):

```bash
docker compose up --build
```

Then `python samples/check.py` runs the public check. No API key is needed.

To try it by hand, open FastAPI's interactive API page at http://localhost:8000/docs. Every
endpoint, including `/chat`, can be tried there in the browser. Run `POST /ingest` first, so there
is data to ask about.

| Mode | Score on our own evaluation set |
|---|---|
| Rules (the default, no key) | **60 / 69** |
| LLM (optional, `gemini-3.5-flash-lite`) | **62 / 69** |

- [`NOTES.md`](NOTES.md): three decisions, when the LLM is called, an AI mistake, what breaks at
  1 lakh articles, cost and latency
- [`eval/results.md`](eval/results.md): every evaluation case, including the ones that still fail
- [`ASSIGNMENT.md`](ASSIGNMENT.md): the original assignment brief

## What it is

A backend that reads company news from an unreliable feed, turns it into events and per-company
sentiment (with exact quotes as evidence), and answers chat messages about it: English and
Hinglish, typos, follow-ups, "which one do you mean?", delete with confirmation, and refusal of
investment advice.

It runs fully **without any LLM key** (rules mode, the default). With a Gemini or OpenAI key it
can also run in **LLM mode**: the LLM reads each new article once at ingest time, our code checks
every answer, and the rules take over whenever a check fails. Which mode scores best is under
[LLM mode](#llm-mode-optional) below.

## Run it (one command)

```bash
docker compose up --build
```

This starts the provided news feed on port 9000 and the service on port 8000.
Then, in a second terminal, run the public check (standard library only):

```bash
python samples/check.py
```

Or try it by hand. On Windows PowerShell, write `curl.exe` instead of `curl`.

```bash
curl -X POST localhost:8000/ingest -H "Content-Type: application/json" -d "{\"feed_url\": \"http://localhost:9000\"}"
curl localhost:8000/companies/KOVM/timeline
curl -X POST localhost:8000/chat -H "Content-Type: application/json" -d "{\"session_id\": \"s1\", \"message\": \"What happened to Kovrin?\"}"
```

An ingest of the sample feed takes about 10–20 seconds, because the feed rate-limits requests and
injects errors, slow pages and broken JSON on purpose. Without Docker on Windows it can take about
50 seconds, because `localhost` tries IPv6 first and the feed listens on IPv4 only.

**Your own feed:** to use your own feed on port 9000 instead of ours, start only the service
with `docker compose up --build api`. Inside Docker the service sends `localhost` feed
addresses to the host machine, so `{"feed_url": "http://localhost:9000"}` still works.

**Without Docker** (Python 3.12), use three terminals:

```bash
python -m venv .venv
.venv\Scripts\activate             # Windows. On macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python feed/server.py              # terminal 1: the feed on port 9000
uvicorn app.main:app --port 8000   # terminal 2: the service on port 8000
python samples/check.py            # terminal 3: the check
```

## LLM mode (optional)

With no key the service runs in rules mode and needs nothing else. To turn on LLM mode, copy the
example settings file:

```powershell
Copy-Item .env.example .env        # macOS/Linux: cp .env.example .env
```

Put your key after `GEMINI_API_KEY=` (or `OPENAI_API_KEY=`) in `.env`, then run
`docker compose up --build` as above. Docker Compose reads `.env` and passes the key to the
service. `.env` is in `.gitignore`, so it is never committed. Without Docker, set the variable in
the terminal that runs uvicorn, for example `$env:GEMINI_API_KEY = "your-key"` in PowerShell.
The service log says which mode it is in (`Analyzer: LLM mode: gemini ...`).

- **Model:** `gemini-3.5-flash-lite` by default (light and cheap). `LLM_MODEL` picks another one.
- **What the LLM does:** during `/ingest` it reads each new published article version once. It
  says which listed companies the article is about, and for each one the event type, status,
  value, sentiment and the number of the best quote sentence. Our code checks every part and
  copies the quote from the article itself (`NOTES.md`, section 2). The checked answer is cached,
  so later ingests do not ask again.
- **What it never does:** the chat, refusing investment advice, delete confirmations and merging
  events are rules in both modes. A chat message never calls the LLM.
- **Time limit:** one ingest spends at most 60 s on LLM calls. A free-tier key is rate limited, so
  the LLM may read only part of a big feed. The rules read the rest now, and the LLM reads them on
  a later ingest.

| Mode | Our eval | Sample feed, first ingest |
|---|---|---|
| Rules (default, no key) | 60 / 69 | 10–20 s |
| LLM (`gemini-3.5-flash-lite`) | 62 / 69 | about 50–60 s (about 2 s per article) |

**Which mode scores best:** LLM mode, by a small margin on our eval (62 vs 60 of 69). The LLM got
there with no tuning on these cases, while the rules were fixed after their first run (50 / 69).
Rules mode is the default and the most predictable: the same input always gives the same output,
with no network and no cost. On the sample feed both modes give the same key facts: Kovrin's one
recall of 21000, the denied Nimbus acquisition, Nimbus's deal of 165 and no Sahyadri order.

## Bonus: real news from GDELT

Optional, and not part of the scored contract. By default `POST /ingest` reads the feed, exactly
as before. When the body says `"source": "gdelt"` and lists companies, the service instead asks
[GDELT DOC 2.0](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/) (free, no key) for recent
English articles that name each company. It stores them through the same validation, analyzer
and endpoints as feed articles. Example body:

```json
{"source": "gdelt", "companies": [{"ticker": "TATAMOTORS", "name": "Tata Motors", "aliases": []}]}
```

Send it from the `/docs` page, or with curl:

```bash
curl -X POST localhost:8000/ingest -H "Content-Type: application/json" -d "{\"source\": \"gdelt\", \"companies\": [{\"ticker\": \"TATAMOTORS\", \"name\": \"Tata Motors\", \"aliases\": []}]}"
```

Then `GET /companies/TATAMOTORS/timeline`, `/sentiment` and the chat work as usual. GDELT gives
headlines only and allows one request every 5 seconds, so each company takes at least 5 seconds.
`NOTES.md` (section 6) lists the limits.

## Tests and evaluation

```bash
python -m pytest                          # unit and API tests (one test starts the real feed)
python eval/run_eval.py                   # our evaluation set; writes eval/results.md
python eval/run_eval.py --mode llm        # the same in LLM mode (needs a key, ~20 LLM calls); writes eval/results_llm.md
python eval/scale_check.py 1000 10000     # timing at larger sizes (used in NOTES.md)
```

The evaluation uses our own made-up companies and articles (not the sample feed): 20 article
cases, 9 timeline cases and 39 chat messages. Current score: **60 / 69** in rules mode and
**62 / 69** in LLM mode. The first run, before any fix, scored 50 / 69. The failures that remain
are in [`eval/results.md`](eval/results.md) and [`eval/results_llm.md`](eval/results_llm.md). How
the set was built is in [`eval/README.md`](eval/README.md).

## Architecture

```
            POST /ingest
                 |
feed :9000 --> feed_client.py --> ingest.py --> SQLite (db.py)
  pages, retries   validate, newest version       |
                                                  v   rebuilt after every ingest
                                     analyzer.py  (one article -> facts per company)
                                     events.py    (merge facts -> events + sentiment rows)

LLM mode only: ingest.py --> llm.py (new article versions -> checked facts, cached in SQLite;
               events.py uses them instead of analyzer.py for those articles)

GET /companies/{ticker}/timeline, /sentiment  --> SQL lookup by ticker

POST /chat --> chat.py: pending delete? -> safety -> resolve.py (which companies)
                        -> intent (keywords) -> replies.py (text from stored data only)
```

1. **Ingest.** `feed_client.py` reads every page by cursor. It retries 429 (waiting for
   `Retry-After`), server errors, timeouts and broken JSON with growing pauses.
   `ingest.py` rejects invalid records and keeps the highest version of each id. Everything is
   written in **one transaction**, so a failed ingest changes nothing, and ingesting twice gives
   the same data. In LLM mode, `llm.py` is called **before** that transaction, so no database lock
   is held while waiting for the network.
2. **Understand.** In the same transaction, all events are rebuilt from scratch.
   - `analyzer.py` cleans the HTML and splits the text into sentences. For each sentence it finds
     the companies (full name, ticker or alias; a shared alias only when the article names one of
     its owners in full), then reads the event type, status, value and sentiment, and picks an
     exact quote.
   - Prompt-injection sentences are dropped, never obeyed.
   - In LLM mode, an article with a cached, checked LLM answer uses that answer instead of
     `analyzer.py`.
   - `events.py` merges reports of the same company and event type within 7 days into one event.
     The latest non-rumour report sets the status, so a denial wins over a rumour. The latest
     correction sets the value.
   - Withdrawn articles and deleted companies are skipped.
3. **Read.** Timeline and sentiment are plain SQL lookups by ticker.
4. **Chat.** Every message goes through a fixed order of checks:
   1. a delete waiting for yes / no
   2. safety (investment advice and attempts to change the rules are refused)
   3. which companies (exact names, typos via `difflib`, session memory, ask when ambiguous or
      unknown)
   4. the intent, by English and Hinglish keywords
   5. a reply built only from stored data
   
   Session memory is one JSON row per `session_id` in SQLite. Replies never repeat the user's text.

| File | Job |
|---|---|
| `app/main.py` | The five endpoints from `API_CONTRACT.md` |
| `app/schemas.py` | Request and response shapes, with the allowed values |
| `app/feed_client.py` | Reading the feed: pagination and retries |
| `app/gdelt_client.py` | Bonus only: real headlines from GDELT, as feed-format records |
| `app/ingest.py` | Validation, newest version, storing |
| `app/db.py` | SQLite tables and queries |
| `app/text.py` | Small text helpers (HTML cleaning, sentences, word matching, numbers) |
| `app/analyzer.py` | One article -> facts per company |
| `app/llm.py` | LLM mode only: one article -> facts per company from Gemini or OpenAI, checked |
| `app/events.py` | Facts from all articles -> events and sentiment rows |
| `app/resolve.py` | Which companies a chat message is about |
| `app/chat.py` | The chat's order of checks and session memory |
| `app/replies.py` | Reply texts |
| `app/rules.py` | **Every keyword list**, in one place |

Company names and aliases always come from the feed (`GET /v1/companies`), or for the GDELT bonus
from the request. No sample company,
ticker or article is written into the logic. Dependencies: FastAPI, uvicorn, httpx and pytest.
Everything else is the Python standard library.

## Limits

These are measured, not guessed. Details are in `NOTES.md` and `eval/results.md`.
- **One event type per sentence.** "X won an order, while Y lost a contract" gives both companies
  an order win.
- **Word counting.** Words are counted without knowing what they describe ("bad loans rose"
  counts as good news), and there is no negation.
- **Capitalised common words.** An alias must match with its exact capitals, so "amber alert" is
  ignored. But a capitalised common word still counts: if a company's alias is "Bharat", then
  "Bharat's economy grew 7%" is read as good news for that company. The same happens when a
  common-word alias starts a sentence.
- **No synonyms in chat.** "The finance company" does not find "Finserv".
- **LLM mode is not fully repeatable.** Two full eval runs both scored 62 / 69, but one article
  case passed in one run and failed in the other. It also misses some events, such as a company
  losing a client.
- **Scale.** At 1 lakh articles the design breaks in several places: a very long ingest, the
  database locked during the rebuild, and steady news merging into one giant event.
