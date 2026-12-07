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
- 2026-12-07, P1 (to do in P2): In Docker, `localhost:9000` from the caller means the container itself (tested: ConnectError; `feed:9000` and `host.docker.internal:9000` work). Plan: when an env var is set, swap `localhost` in `feed_url` for `host.docker.internal`. That works for our compose feed and for a grader's own feed on the host.

## Rejected alternatives
- 2026-12-07, P0: Embeddings / vector search. A SQL lookup by ticker is enough here and is easier to explain.
- 2026-12-07, P0: Poetry / pyproject packaging. A plain `requirements.txt` has fewer moving parts.
- 2026-12-07, P1: `network_mode: host` for the service. On Windows and Mac Docker Desktop it needs a manual setting, so it is not reliable for graders.
- 2026-12-07, P1: `network_mode: "service:feed"` (share the feed's network). It breaks if graders run their own feed instead of ours.
- 2026-12-07, P1: Returning a fake example event from the skeleton. Empty lists are valid shapes and cannot be mistaken for real data.

## Feed behaviour (read from feed/server.py, needed in Phase 2)
- Needs header `X-Api-Key: demo-key`, otherwise 401.
- Rate limit: 4 requests per 2 seconds, then 429 with `Retry-After: 1`.
- Page size 6, but every page after the first also repeats the last record of the page before, so duplicates are normal.
- Faults happen once per run: page 1 gives 500, page 2 sleeps 8 s, page 3 returns cut-off JSON. Asking for page 0 resets them, so every ingest sees them.
- n006 and n010 come again later as version 2; n010 v2 is `withdrawn`.
- n019 contains a prompt-injection sentence. Article text is data, never instructions.

## AI mistakes caught
- (none yet)
