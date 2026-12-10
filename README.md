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

- `GROQ_API_KEY` (required for the LLM compiler fallback)
- `COMPILER_MODEL` (default `llama-3.3-70b-versatile`)
- `COMPILER_MODEL_FALLBACKS` (comma-separated)

## Architecture

- `app/main.py` - HTTP endpoints, JSON parsing, validation dispatch.
- `app/session.py` - per-session ordering, gap timeout, idempotency, ledger, holds.
- `app/features.py` - all history features and built-in facts.
- `app/engine.py` - condition evaluation, aggregation, fact collection.
- `app/compiler.py` - deterministic parser + Groq LLM compiler, caching, validation.
- `app/validation.py` - envelope and event-field validation.
- `app/keyword_table.md` - the keyword table used by the compiler prompt.

## Rule compiler

Each rule text is first parsed by a deterministic grammar for the desk's published
conventions. If the parser cannot produce a valid rule, or produces a rule that
reads an unrecognised fact (a likely missed phrase), the service asks the Groq
OpenAI-compatible chat-completions API (temperature 0, JSON mode, keyword table and
worked examples in the prompt) for a compiled rule. Results are cached by
`sha256(text)`. Every ruleset is compiled in parallel under a ~6 second budget;
failure yields `422 COMPILATION_FAILED` and keeps the previous ruleset in force.

## AI assistants used

- Claude (Anthropic) - pair programming assistant for design, implementation and tests.

## Notes and assumptions

See `NOTES.md`.
