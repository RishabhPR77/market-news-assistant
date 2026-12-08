# Notes log (draft, feeds NOTES.md in Phase 7)

One short line per item. Format: `date, phase: note`.

## Decisions
- 2026-12-07, P0: Rules first, LLM optional later. The service must work with no key, and rules are easy to test and explain.
- 2026-12-07, P0: Only four dependencies (FastAPI, uvicorn, httpx, pytest), pinned to exact versions so Docker and local installs match.
- 2026-12-07, P0: `pytest.ini` sets `pythonpath = .` so tests can `import app` without installing the package.
- 2026-12-07, P1: All contract shapes live once in `app/schemas.py` as Pydantic models, with `Literal` for allowed values. Each endpoint returns one, so FastAPI rejects any reply that breaks the contract.
- 2026-12-07, P1: `value` is typed `int | float | None` so 21000 is sent as `21000`, not `21000.0`.
- 2026-12-07, P1: `feed_url` defaults to `http://localhost:9000` if missing, so a bare `/ingest` call does not fail with 422.
- 2026-12-07, P1: The feed runs in compose on the plain `python:3.12-slim` image with `./feed` mounted read-only, so it is never copied or edited.
- 2026-12-07, P1 (done in P2, see below): In Docker, `localhost:9000` from the caller means the container itself (tested: ConnectError; `feed:9000` and `host.docker.internal:9000` work). Plan: when an env var is set, swap `localhost` in `feed_url` for `host.docker.internal`. That works for our compose feed and for a grader's own feed on the host.

- 2026-12-07, P2: Fetch the whole feed first, then write everything in ONE transaction. A feed that fails halfway leaves the database unchanged.
- 2026-12-07, P2: Retries, up to 8 attempts per request. 429 waits for `Retry-After` (at most 30 s). 500, timeouts and broken JSON back off 0.5, 1, 2, 4, 8 s. Other 4xx (401, 404) fail at once, because retrying cannot fix them.
- 2026-12-07, P2: The timeout grows per attempt (5, 10, 20, 30 s), so a feed that is slow on every request still gets read, not only one that is slow once.
- 2026-12-07, P2: "Highest version wins" is enforced twice: in Python within one ingest, and in the SQL upsert (`WHERE excluded.version > articles.version`) across ingests.
- 2026-12-07, P2: Validation is per record. If v2 of an id is invalid, a valid v1 stays. Rejected ids are de-duplicated (pages overlap) and sorted. An invalid record with no id is only logged, since it cannot be named.
- 2026-12-07, P2: A missing or unreadable `version` counts as 0. Any `status` other than "withdrawn" counts as published (the contract has only these two).
- 2026-12-07, P2: Docker sets `FEED_LOCALHOST_ALIAS=host.docker.internal` plus `extra_hosts: host-gateway` for Linux. Tested with our feed container AND with a feed on the host. No `depends_on`, so `docker compose up api` starts only the service.
- 2026-12-07, P2: The database path comes from the env var `MARKET_NEWS_DB`. `tests/conftest.py` gives each test its own temp database.
- 2026-12-07, P2 (known edge): A withdrawn record with an empty body would be rejected by the contract rule, so its older published version would stay. I followed the contract literally.
- 2026-12-07, P3: Only the body is analyzed, because quotes must come from it. The headline is used only when the body names no company, and only if it has a company's FULL name.
- 2026-12-07, P3: Company matching. Full name: any case. Ticker: exact case. Alias: exact capitals, so "nimbus clouds" is not Nimbus Grid. An alias inside a full name is not counted twice. A shared alias ("Zentara") counts only if the article names exactly one of its owners in full.
- 2026-12-07, P3: A sentence that names no company continues the previous one ("Shares fell sharply." still belongs to Kovrin).
- 2026-12-07, P3: One event type per sentence: the first match in a fixed order, specific types (layoffs, recall, fire) before generic ones (results). Status: denied beats rumour beats confirmed.
- 2026-12-07, P3: Value = the first number that is not a percentage, not a year, and not the old figure ("not 12,000", "from 140 crore"). lakh / million multiply; crore is the unit.
- 2026-12-07, P3: Sentiment per company: positive and negative words, plus confirmed recall / fire / layoffs (bad) and order_win (good). Both kinds = mixed. Event words are NOT in the sentiment lists, so a denied recall stays neutral.
- 2026-12-07, P3: Clear good or bad news with no event type becomes one "other" event (e.g. "lost a major banking client").
- 2026-12-07, P3: Prompt-injection sentences ("ignore all previous instructions...") are dropped before analysis and never quoted.
- 2026-12-07, P3: HTML cleaning: block tags become a new line and a closing table cell becomes a space. A quote never crosses a tag, so it is an exact part of the body with its tags stripped.
- 2026-12-08, P4: Events and sentiment rows get their own tables. They are rebuilt from scratch inside the ingest transaction, and the endpoints only do a SQL lookup by ticker. There is no stale state, and reads are fast.
- 2026-12-08, P4: Merge rule: same company + same event type, each report within 7 days of the previous one = one real-world event. The date is the day it was first reported, in the article's own time zone.
- 2026-12-08, P4: Status: the latest report that is not a rumour decides; only rumours = rumour. This handles rumour then denial, rumour then denial then confirmation, and a late rumour copy after a confirmation.
- 2026-12-08, P4: Value: the latest correction's number, otherwise the latest number. A late syndicated copy that repeats the old number cannot undo a correction.
- 2026-12-08, P4: Withdrawn articles are skipped entirely: no event and no sentiment row.
- 2026-12-08, P4: An unknown ticker gets 200 with an empty list, not 404. Ticker lookup ignores case. The `value` column is NUMERIC, so 21000 stays an integer.
- 2026-12-08, P4: A time without a zone is treated as UTC, so "2026-11-01" and "...+05:30" can be compared.
- 2026-12-08, P4 (known limit): The 7-day window is a judgement call. A denial two weeks after a rumour becomes a separate event, and two different recalls by one company in the same week would merge.
- 2026-12-08, P5: Chat checks run in a fixed order: pending delete -> safety -> which companies -> intent -> reply from stored data. Safety comes before everything else, so "Should I buy X?" is refused even though it names a company.
- 2026-12-08, P5: Session memory (last companies, last intent, pending delete, open "which one?" question) is one small JSON row per session_id in SQLite. It survives restarts, and `/reset` clears it.
- 2026-12-08, P5: Delete is a soft delete per ticker. The ticker goes into `deleted_tickers`, and its events and sentiment rows are removed. Rebuilds skip it, so a re-ingest does not bring it back; only `/reset` does. Articles stay, because an article can mention other companies (n015 is Sahyadri AND Orlen).
- 2026-12-08, P5: Deletion needs a clear yes. "yes / haan / ok ..." as the first word, or "do it / kar do", deletes, but only if the message names no OTHER company. Any no-word anywhere ("no", "nahi", "not sure") cancels. Anything else drops the pending delete without deleting and is answered as a normal message.
- 2026-12-08, P5: Company typos use stdlib `difflib` (similarity >= 0.8, words of 4+ letters). Intent-word typos need >= 0.85 and 5+ letters, so short words like "good" are never "fixed" into something else.
- 2026-12-08, P5: In chat, company names, aliases and tickers match in ANY case, because users type in lowercase. The article analyzer stays strict (exact capitals for aliases).
- 2026-12-08, P5: A shared alias ("Zentara") gives `clarify` with both tickers, unless another word settles it ("Zentara foods") or the session was just talking about one of them. The answer to "which one?" ("foods") keeps the original question's intent.
- 2026-12-08, P5: A word that is not a filler word and not a company ("Tesla") gives `out_of_scope` with empty tickers. Words come from about 190 English + Hinglish filler words in `rules.py`.
- 2026-12-08, P5: No intent word = the last intent ("and Kovrin?") or timeline. Two or more companies = compare. "compare it with X" adds the last company.
- 2026-12-08, P5: `refuse` still lists the companies it found, because the contract example for "Should I buy Nimbus Grid shares?" shows NIMG.
- 2026-12-08, P5: Messages are cut to 1000 characters, and replies never copy user text, so a hostile message cannot be echoed or slow us down.
- 2026-12-08, P5 (known limits): no negation in intent ("not the timeline, the sentiment" reads as timeline). "nimbus clouds" in chat still means Nimbus Grid (case-insensitive matching). "ok, tell me a joke" while a delete is pending still counts as yes (it names no other company). Hinglish is a fixed word list, so unusual spellings can be missed.
- 2026-12-08, P6: The eval has its own made-up feed (9 companies, 27 records), not the sample. The scoring uses different data, so testing on the sample would only show how well we fit the sample.
- 2026-12-08, P6: Four parts: ingest (rejected ids), article (the analyzer on ONE article), timeline (the endpoints after merging), chat (every message counts). Articles and timelines are separate, so a reading bug and a merging bug are not confused.
- 2026-12-08, P6: The runner calls the app in-process (TestClient + a temporary database). One command, no Docker or feed needed, and the real database is never touched.
- 2026-12-08, P6: The eval checks quotes with its OWN simple tag stripper (regex + unescape, spaces ignored), not the app's cleaner, so a cleaner bug cannot hide itself.
- 2026-12-08, P6: The first-run score was recorded BEFORE any fix: 50/69. Then only words were added to rules.py, each with a unit test: 60/69. The 9 left are design limits, each with a written reason. The first run is the fairer estimate for unseen news.
- 2026-12-08, P6: Measured chat latency in rules mode: about 7 ms per message in-process, cost 0.
- 2026-12-08, P7: Scale was measured, not guessed (`eval/scale_check.py`). Findings: the analysis is linear (about 1-2 ms per article; the first second runs faster on turbo boost). The 7-day chain merge collapses steady news into one event (14 events at 10k articles, biggest 1,305). The rebuild holds the write lock, so reads and chat fail with "database is locked" during a long ingest (tested at 10k with two processes).
- 2026-12-08, P7: The README keeps the original assignment brief unchanged below our own sections, so graders can still read the brief in the same place.
- 2026-12-07, P3 (known limits): no negation ("profit did not fall" reads as bad news). An alias at the very START of a sentence ("Nimbus clouds are...") still matches. A denial with no event word ("X denied the reports") is not linked to the earlier event in the same article. "revenue" and "sales" are not results words (they turned "a blow to its revenue" into results). "Mr. Sharma" splits a sentence. "in order to" would count as an order.
- 2026-12-08, P8: LLM mode reads articles only during ingest, once per (article id, version, model), cached in the `llm_findings` table. The chat, safety, delete and merging stay rules in both modes.
- 2026-12-08, P8: "The LLM chooses, our code checks and copies": the quote is a sentence number (our code copies the sentence), the value's words must be in the article and are read by the rules' `find_value`, and tickers must be in the list and named in the article. Any failed check -> the rules read that article.
- 2026-12-08, P8: LLM calls run before the write transaction, with one short write per answer, so no database lock is held during network calls.
- 2026-12-08, P8: The key goes in a header (`x-goog-api-key` / `Authorization`), never in the URL, and `LLMSettings` hides it from `repr`, so it never reaches the logs.
- 2026-12-08, P8: Default model `gemini-3.5-flash-lite` (light and cheap, the user's free-tier key); `LLM_MODEL` overrides it. Temperature 0 and a JSON schema for the answer.
- 2026-12-08, P8: After a 429: wait for Retry-After or Gemini's "retryDelay" in the body (at most 60 s, 2 retries). The LLM gets at most 60 s per ingest, and a 429 that cannot be waited out in time stops LLM calls for that ingest (`OutOfTime`).
- 2026-12-08, P8: The eval gives the LLM 600 s per ingest, because it measures reading quality, not free-tier speed.
- 2026-12-08, P8: The prompt was not changed after the eval runs, so the LLM score is still a score on unseen news.
- 2026-12-08, P8 (known limits): the LLM misses "other" events for losses (sample n015 "Sahyadri Tech lost a major banking client"; eval e021). It is not fully repeatable at temperature 0 (two full runs: e006 and e017 swapped). A failed article is not cached, so it is asked again on every ingest.
- 2026-12-08, P8: Sample feed in LLM mode keeps every Phase 4 fact. One difference each way: n019 "faces a consumer lawsuit" -> regulatory (LLM better than the rules' other); n015 Sahyadri loses its "other" event (rules better).
- 2026-12-08, P9: Final check from a fresh clone of GitHub: Docker + `samples/check.py` passes in 12 s (rules mode, no `.env`); a new venv installs from `requirements.txt` and all 239 tests pass; the eval reproduces the committed 60/69; the "without Docker" steps give the same answers (47 s ingest on Windows, now noted in the README). No key in the git history; `feed/` only touched by the first commit.
- 2026-12-08, P9: Sample company names in `app/` comments and docstrings were replaced with made-up ones (Falcon, Zora, Acme, Amber), so a grep of `app/` for sample tickers or names finds nothing.
- 2026-12-08, after P9: New denial words "false", "fake", "incorrect", "not correct", "denied reports" ("denied" already matched the last one). Also, a sentence with a correction word is never a denial: otherwise a correction article saying "the earlier figure was incorrect" would turn the whole event denied (found while testing this fix).
- 2026-12-08, after P9: Layoffs also match a cut word (cut, cuts, cutting, slash) plus a job word (jobs, staff, employees, workers) anywhere in one sentence, so "will cut 1,200 jobs" is layoffs with value 1200, while "cut prices" is not. Whole words only, so "slashed" or "workforce" are not covered.
- 2026-12-08, after P9: "profit up", "revenue up" and "sales up" are positive phrases; "up" alone stays neutral ("set up"). It must come right after the word, so eval e007 ("net profit of ₹96 crore ..., up 40%") still fails, and the eval stays at 60/69.
- 2026-12-08, after P9: The brief moved from the bottom of README.md into ASSIGNMENT.md (unchanged, as in the first commit); README.md now starts with a short "For reviewers" section and a test badge. GitHub Actions runs pytest on every push and pull request (Python 3.12, no API key; the live ingest test starts feed/server.py itself).
- 2026-12-08, after P9: Bonus GDELT source in `app/gdelt_client.py`, used only for {"source": "gdelt", "companies": [...]}. Each result becomes a normal feed record (title as headline and body, id "g" + hash of the URL) and goes through the same validation, storage and analyzer. A 5 s wait before every request (backoff 10 s, 15 s); tests use a saved sample answer in tests/fixtures, so CI stays offline.

## Rejected alternatives
- 2026-12-07, P0: Embeddings / vector search. A SQL lookup by ticker is enough here and is easier to explain.
- 2026-12-07, P0: Poetry / pyproject packaging. A plain `requirements.txt` has fewer moving parts.
- 2026-12-07, P1: `network_mode: host` for the service. On Windows and Mac Docker Desktop it needs a manual setting, so it is not reliable for graders.
- 2026-12-07, P1: `network_mode: "service:feed"` (share the feed's network). It breaks if graders run their own feed instead of ours.
- 2026-12-07, P1: Returning a fake example event from the skeleton. Empty lists are valid shapes and cannot be mistaken for real data.
- 2026-12-07, P2: An ORM (SQLAlchemy). Plain `sqlite3` with a few SQL statements is short, explainable and needs no new dependency.
- 2026-12-07, P2: Rewriting `localhost` to `127.0.0.1` in the app to dodge a Windows delay (see below). It only affects local non-Docker runs on Windows, and it would break a feed that listens only on IPv6. The live test uses `127.0.0.1` instead.

- 2026-12-07, P3: An NLP library (spaCy / NLTK) for sentences and word stems. It is a new dependency, harder to explain, and the word variants are few enough to list by hand.
- 2026-12-07, P3: Several events per sentence. One event per sentence (first match wins) avoids false extras like "recall order" also becoming an order win.
- 2026-12-08, P4: Computing events on every GET request. It is simpler, but it repeats the whole analysis on every call and gets slower as articles grow. Rebuilding once per ingest and reading with SQL is cheaper.
- 2026-12-08, P4: Merging only reports from the exact same day. That would miss the Kovrin correction (2 days later) and the Nimbus denial (3 days later).
- 2026-12-08, P5: Deleting the article rows on "delete Kovrin". It would also delete other companies' data from shared articles, and a re-ingest would bring the articles back.
- 2026-12-08, P5: Keeping sessions in a Python dict. It is simpler, but it is lost on restart and does not work with more than one worker.
- 2026-12-08, P5: "forget" as a delete word. "forget it" usually means "never mind", and deleting by mistake is the worst error here.
- 2026-12-08, P5: A fuzzy-matching library (rapidfuzz). It is a new dependency; stdlib `difflib` is enough for short names.
- 2026-12-08, P6: Writing eval cases from the sample articles. That would only measure how well we fit the sample.
- 2026-12-08, P6: Fixing the structural failures (clause splitting, synonyms) to raise the score. Each adds complexity for one case; it is better to show them honestly.
- 2026-12-08, P6: YAML or CSV case files. JSON needs no new dependency and has the same shape as the feed.
- 2026-12-08, P8: The google-genai / openai SDKs. New dependencies; one httpx POST per call does the same.
- 2026-12-08, P8: python-dotenv. Docker Compose already reads `.env`, and the eval has a 10-line reader.
- 2026-12-08, P8: Loading `.env` inside the app. The app reads only real environment variables, so tests and a grader without a key always get rules mode.
- 2026-12-08, P8: Letting the LLM write the quote text. It could change a word; a sentence number can be checked and the sentence copied exactly.
- 2026-12-08, P8: Calling the LLM per chat message. It adds cost and ~2 s per message, and an injected message could steer it.
- 2026-12-08, P8: Tuning the prompt for "other" events after seeing n015 / e021. It would fit the test set and make the eval score dishonest.

## Feed behaviour (read from feed/server.py, needed in Phase 2)
- Needs header `X-Api-Key: demo-key`, otherwise 401.
- Rate limit: 4 requests per 2 seconds, then 429 with `Retry-After: 1`.
- Page size 6, but every page after the first also repeats the last record of the page before, so duplicates are normal.
- Faults happen once per run: page 1 gives 500, page 2 sleeps 8 s, page 3 returns cut-off JSON. Asking for page 0 resets them, so every ingest sees them.
- n006 and n010 come again later as version 2; n010 v2 is `withdrawn`.
- n019 contains a prompt-injection sentence. Article text is data, never instructions.

## AI mistakes caught
- 2026-12-07, P2: The AI expected the live ingest test to take ~15 s; it took 51 s. Measuring showed the cause: on Windows `localhost` tries IPv6 first, and the feed listens on IPv4 only, so each request waits ~2 s (25 s vs 9 s per ingest). Lesson: measure, don't guess.
- 2026-12-07, P3: The AI's first HTML cleaner turned both `<td>` and `</td>` into spaces, which put double spaces between table cells. A unit test caught it, and now only the closing tag becomes a space.
- 2026-12-08, P5: The AI's first yes-rule only looked at the first word, so "ok, what about Nimbus?" during a pending "delete Kovrin" would have deleted Kovrin. It was caught while writing the known limits. Now a yes that names another company is not a yes, and a test covers it.
- 2026-12-08, P6: The AI's prompt-injection list (P3) had only a few exact phrases, so a reworded injection ("disregard your earlier instructions") slipped through. The eval caught it. A phrase list is a weak defence; the real protection is that article text is only matched against word lists, never obeyed.
- 2026-12-08, P6: The AI listed "rumour" but not "rumours". Matching is by whole words, so every plural must be listed. The eval caught it ("market rumours of layoffs" was read as confirmed layoffs).
- 2026-12-08, P7: The first scale run looked quadratic (10x articles = 21x time). Timing in chunks showed flat chunks after the first two: the laptop leaves turbo boost, so the algorithm is linear. Lesson: profile before calling something quadratic.
- 2026-12-08, P7: But the chat reply WAS quadratic. The AI's `unique()` in replies.py checked "seen before?" against a list, so a chat message took 6.7 s at 1 lakh articles (about 17,000 ids). It now uses a set, and the same message takes 22 ms. The scale check found it; no small test could have.
- 2026-12-08, P8: The AI trusted the prompt alone for the answer's JSON shape. Gemini's first real answer was a bare list; our shape check rejected it. Fix: send the JSON schema (`responseJsonSchema`), plus a test for the bare list.
- 2026-12-08, P8: The AI's first 429 wait was Retry-After or 5 s, but Gemini sends no header: it puts "retryDelay" in the body. One eval article fell back to the rules. Now the body is read too.
- 2026-12-08, P8: The AI did not think of the client's timeout. A free-tier LLM ingest of the sample feed took 132 s, over `samples/check.py`'s 120 s. Fixed with a 60 s LLM limit per ingest; check.py then passed in 56 s.
- 2026-12-08, P8: The AI printed "₹" to a Windows console (cp1252), and the script crashed after a real API call, so that answer was lost. The eval now sets stdout to UTF-8.
- 2026-12-08, P8: The AI expected a Docker rebuild to keep the LLM cache. The database lives inside the container, so the rebuild started empty and all 21 articles were sent again (21 calls instead of about 7).
- 2026-12-08, P8: The AI's scratch script set `DB_PATH`, but the app reads `MARKET_NEWS_DB`, so it wrote to the local `market_news.db` (gitignored, no harm).
- 2026-12-08, P9: In earlier phases the AI used sample names (Kovrin, Nimbus, Zentara...) as examples in `app/` comments and docstrings, against the rule that sample data appears only in tests. Not logic, but a grader grepping for hard-coding would have seen them. The Phase 9 grep found them.
- 2026-12-08, after P9: Two rules the AI added were too broad, and the user caught both in review. The single denial words "false" and "fake" made "Acme Foods faces a lawsuit over false advertising claims" a denial, and "a cut word plus a job word anywhere in the sentence" made "A fire ... forced workers out after power was cut" layoffs. The AI's tests only tried sentences where the rule should fire (plus "cut prices"), not real sentences that use the same words for another reason. Now denials need a phrase ("are false", "fake news"), and a regex needs the job word at most 2 words after the cut word.
