# Notes

Short answers to the five questions in the brief ([ASSIGNMENT.md](ASSIGNMENT.md)). Every number here was measured on my laptop
(Windows 11, Python 3.12), not estimated, unless it says "computed".

## 1. Three decisions, and what I rejected

### Decision 1: rules first; the LLM is optional and only reads articles
All understanding is keyword rules in one file (`app/rules.py`) plus small, testable functions.
- **Why:** the service must work with no key, and scoring is automatic, so the same input should
  always give the same output. Rules cost nothing and answer in milliseconds. And I can explain
  every decision the system makes, which matters for the interview.
- **Rejected:**
  - **LLM-first extraction.** It costs money and time per article, gives different answers on
    different runs, and its output would need checking anyway. The optional LLM mode (section 2)
    later measured all three: about 2 s and $0.0005 per article, one eval case that changed
    between two runs, and answers that our checks reject.
  - **Embeddings / vector search.** The contract only ever asks about one ticker, so a SQL lookup
    by ticker is all the "retrieval" needed.
  - **spaCy / NLTK.** Another dependency to install and explain, for a few word forms I can list
    by hand.
- **Price paid:** wording the lists don't cover is missed. The first eval run scored 50 / 69 on
  news the rules were not written from.
- **Later:** an optional LLM mode replaces only the analyzer, one article at a time, and only when
  its answer passes our checks. Everything else stays rules (section 2).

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

**Rules mode (no key, the default): never.** **LLM mode** (`GEMINI_API_KEY` or `OPENAI_API_KEY`
is set): only to read articles during `/ingest`.

**When it is called:**
- once per new published article version. The checked answer is cached in SQLite by article id,
  version and model, so the next ingest does not ask again. Withdrawn articles are never sent.
- before the database write transaction, so no lock is held while waiting for the network
- for at most 60 s per ingest. A free-tier key is rate limited, and a client may wait only 120 s
  for `/ingest` (`samples/check.py` does). Articles left over are read by the rules now and by
  the LLM on a later ingest.

**What it is sent:** the company list from the feed, and the article's sentences, numbered.
Prompt-injection sentences are removed first, and the instructions say the article is untrusted.

**The LLM chooses, our code checks and copies.** The answer is used only if every check passes;
otherwise the rules read that article:
- the JSON has the exact shape (Gemini is sent the JSON schema)
- each ticker is in the company list, and that company is really named in the article
- event type, status and sentiment are allowed values, at most one event per type
- the quote is a sentence **number**, and our code copies that sentence, so a quote is always exact
- the value's words must be in the article, and the rules' own `find_value` turns them into the
  number ("2 lakh" -> 200000). Answers like "18%" or "two weeks" are rejected.

**When it is NOT called, even in LLM mode:**
- the chat: intent, company matching and replies (so chat stays milliseconds and free)
- refusing investment advice and confirming deletes (a model that reads untrusted text must never
  decide these)
- merging, corrections and denials (deterministic code, so the same articles always give the
  same timeline)

**What it changed** (our eval, measured):

| | Rules | LLM |
|---|---|---|
| Article cases | 16 / 20 | 17 / 20 |
| Timelines | 7 / 9 | 8 / 9 |
| Chat (rules in both modes) | 36 / 39 | 36 / 39 |
| **All** | **60 / 69** | **62 / 69** |

- **Better:** the meaning of words ("bad loans rose" is bad news; "up 40%" is good news), and no
  false event for a company that is only mentioned beside a rival's news.
- **Worse:** it once chose a table row ("Net profit ₹75 crore") as the quote, and it called a
  denial ("no plans to ...") positive news.
- **Both fail** "X won an order, while Y lost a contract", in different ways: the rules give
  both companies the same news; the LLM gives Y no event.
- **Not fully repeatable:** two full runs both scored 62 / 69, but one article case passed in one
  run and failed in the other, even at temperature 0.

So LLM mode scores best, by a small margin. Rules mode stays the default: it is free, needs no
network, and always gives the same answer. I did not change the prompt after the eval runs, so
the LLM's score is still a score on unseen news.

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
- **It trusted the prompt for the answer's shape.** The first real Gemini call answered with a
  bare list instead of `{"companies": [...]}`. Our shape check rejected it, so nothing wrong was
  stored. The fix was to send Gemini the JSON schema.
- **It forgot the client's timeout.** With a free-tier key, the first LLM-mode ingest of the
  sample feed took 132 s, because of rate-limit waits. But `samples/check.py` waits only 120 s for
  `/ingest`. Running the check found it. Now the LLM gets at most 60 s per ingest, and the check
  passed in 56 s.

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
6. **LLM mode** (computed from the measured 2 s and $0.0005 per article): 1 lakh articles
   one at a time is about 55 hours of calls and about $50 on the paid tier, once. With the 60 s
   limit per ingest, a free-tier key would need thousands of ingests to read them all.
   - *Fix:* a background job that sends articles in parallel, up to the provider's rate limit.
7. **Smaller problems:**
   - no index on `events.ticker`
   - company matching loops over every company for every sentence (fine for 10 companies, slow
     for 5,000)
   - chat sessions never expire

What does **not** break: SQLite holds 1 lakh rows easily, and a timeline lookup by ticker stays
fast.

## 5. Cost and latency per message

- **Cost per chat message: 0 in both modes.** The chat never calls the LLM.
- **Latency on the sample data:**
  - **in-process** (the eval runner, 39 messages): about 9 ms on average and 14 ms at the slowest
  - **over HTTP to the Docker container** (50 messages, sample data): 5.3 ms on average,
    4.1 ms median, 43 ms at the slowest
- **Latency with more stored news** (most-covered company): 10 ms at 1,000 articles, 7 ms at
  10,000 and 22 ms at 1 lakh. The reply size grows much faster: 4.5 KB to 425 KB (section 4).
- **With an LLM per message** it would add one network call (about 2 s with the model we use)
  plus a per-token price. That is why the LLM stays out of the chat path (section 2).
- **LLM mode costs per article, at ingest, once** (measured with `gemini-3.5-flash-lite`):
  - about 570 input and 135 output tokens, and about 2 s per article
  - on the paid tier ($0.30 per 1M input tokens, $2.50 per 1M output tokens) that is about
    **$0.0005 per article version** (computed); on the free tier it is free but rate limited (in
    our runs Gemini started answering 429 after about 15 quick calls)
  - the sample feed's first ingest takes about 50–60 s instead of 10–20 s; later ingests reuse
    the cached answers

## 6. Bonus: real news from GDELT

`app/gdelt_client.py` reads real headlines from GDELT DOC 2.0 (no key) when `/ingest` gets
`{"source": "gdelt", "companies": [...]}`. What to know about it:
- **Headline only.** GDELT gives a title but no article text, so the title is both headline and
  body. Events, values and sentiment come from one short sentence, so they are weaker than on
  full articles, and every quote is just the headline. GDELT also writes titles with spaces
  around punctuation ("33 , 420 Units"), so we join split numbers back ("33,420") first.
- **Rate limit.** GDELT allows one request every 5 seconds. We wait 5 s before every request
  (10 s and 15 s on retries), so N companies take at least 5 x N seconds inside one `/ingest`.
- **Results change over time.** GDELT returns the most recent matching articles, so the same
  request gives different articles on different days. That is why the tests use a saved sample
  answer instead of the live API.
- **Not part of the scored contract.** Without both fields `/ingest` reads the feed exactly as
  before, and every response shape is unchanged.
