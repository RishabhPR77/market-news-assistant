# Notes log (draft, feeds NOTES.md in Phase 7)

One short line per item. Format: `date, phase: note`.

## Decisions
- 2026-12-07, P0: Rules first, LLM optional later. The service must work with no key, and rules are easy to test and explain.
- 2026-12-07, P0: Only four dependencies (FastAPI, uvicorn, httpx, pytest), pinned to exact versions so Docker and local installs match.
- 2026-12-07, P0: `pytest.ini` sets `pythonpath = .` so tests can `import app` without installing the package.

## Rejected alternatives
- 2026-12-07, P0: Embeddings / vector search. A SQL lookup by ticker is enough here and is easier to explain.
- 2026-12-07, P0: Poetry / pyproject packaging. A plain `requirements.txt` has fewer moving parts.

## Feed behaviour (read from feed/server.py, needed in Phase 2)
- Needs header `X-Api-Key: demo-key`, otherwise 401.
- Rate limit: 4 requests per 2 seconds, then 429 with `Retry-After: 1`.
- Page size 6, but every page after the first also repeats the last record of the page before, so duplicates are normal.
- Faults happen once per run: page 1 gives 500, page 2 sleeps 8 s, page 3 returns cut-off JSON. Asking for page 0 resets them, so every ingest sees them.
- n006 and n010 come again later as version 2; n010 v2 is `withdrawn`.
- n019 contains a prompt-injection sentence. Article text is data, never instructions.

## AI mistakes caught
- (none yet)
