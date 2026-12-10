# Night Watch

Real-time fraud rule-engine API for the RUET CSE Fest 2K27 Night Watch hackathon.

- `GET /health` -> `{"status":"ok"}`
- `POST /decide` -> one response per event

## Run locally

```bash
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q                                        # 162 unit/integration tests
python tests/replay_night0.py --base-url http://localhost:8000
python tests/load_test.py --base-url http://localhost:8000
python scripts/groq_smoke.py                     # live LLM check, needs GROQ_API_KEY
```

The replay harness sends Night 0 in file order, fires the out-of-order wave
concurrently, and compares status plus every graded field for two fresh sessions.
The load test runs 5 sessions x 30 concurrent requests and checks latency,
ledger safety and session isolation.

## Deploy

Render free web service, Python runtime, auto-deploy from `main`.
Start command:

```bash
uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1
```

Environment variables (set in the Render dashboard, never committed):

- `GROQ_API_KEY` (enables the LLM compiler; deterministic parser works without it)
- `COMPILER_MODEL` (default `qwen/qwen3.8-27b`)
- `COMPILER_MODEL_FALLBACKS` (comma-separated, default `openai/gpt-oss-120b`)

Locally, copy `.env.example` to `.env` and fill the key. The app fills only
missing environment variables from `.env`; real environment variables win.

## Architecture

- `app/main.py` - HTTP endpoints, JSON parsing, validation dispatch.
- `app/session.py` - per-session ordering, gap timeout, idempotency, ledger, holds.
- `app/features.py` - all history features and built-in facts.
- `app/engine.py` - condition evaluation, aggregation, fact collection.
- `app/compiler.py` - deterministic parser + Groq LLM compiler, caching, validation.
- `app/validation.py` - envelope and event-field validation.
- `app/keyword_table.md` - the keyword table used by the compiler prompt.

## Rule compiler

When a key is configured, every rule text is compiled by both layers in parallel:
the deterministic grammar for the desk's published conventions and the Groq
OpenAI-compatible chat-completions API (temperature 0, JSON mode, compact keyword
table and a worked example in the prompt). If they agree, the result is used; if
they disagree, a strictly valid rule with only known keyword-table facts wins,
otherwise the deterministic result wins for simple texts and the LLM for texts the
parser marks low-confidence. Disagreements are logged to a bounded in-memory list
(no HTTP endpoint). Results are cached by `sha256(text)`. Every ruleset is compiled
in parallel under a ~6 second budget; failure yields `422 COMPILATION_FAILED` and
keeps the previous ruleset in force.

The prompt is kept compact (~1.6K tokens) because the Groq free tier allows 8K
tokens/minute; the full table in `app/keyword_table.md` is for humans and tests.

## AI assistants used

- Claude (Anthropic) - pair programming assistant for design, implementation and tests.

## Notes and assumptions

See `NOTES.md`.
