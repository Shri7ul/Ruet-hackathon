# Implementation notes

## Assumptions

- Multi-rule aggregation (not specified in the PDFs): if several rules match, the
  final decision is the most severe matched decision (DECLINE > HOLD > APPROVE);
  `reason_codes` are the matched rules' reasons in evaluation order, de-duplicated,
  dropping `NONE` when another reason is present; `matched_rules` is the matched
  ids in evaluation order. This lives in `engine.aggregate`.
- `hold_capacity_per_hour` counts only final HOLDs, keyed by the Dhaka calendar
  date + hour of the held event's `ts`.
- A failed SESSION_START still creates the session and keeps the raw default
  decision/reason; the engine then answers with that default and no facts.
- A failed RULES_UPDATE stores a 422 result under its seq and keeps the previous
  ruleset; its duplicate returns the same 422.
- Money-out responses from pipeline steps 1-2 omit `facts` (allowed by the
  statement); money-out responses that reach the engine include `facts` (possibly
  `{}`).
- The deterministic compiler covers the desk's published phrasings. With a key,
  the LLM compiles every text in parallel as a cross-check; disagreements are
  logged and resolved toward known-fact, strictly valid rules (deterministic for
  simple texts, LLM for low-confidence texts). Without a key the deterministic
  parser runs alone.
- The Groq account used for this build exposes `qwen/qwen3.8-27b`,
  `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `allam-2-7b` (no llama chat
  models). Defaults are qwen primary, gpt-oss-120b fallback.
- The free Groq tier allows 8000 tokens/minute, so the LLM system prompt is a
  compact ~1.6K-token table. A 3-rule ruleset fits; bursts may still see 429s,
  in which case the deterministic result is used for that rule.

## Verification (local, single worker)

- `pytest -q`: 186 passed.
- Night 0 replay, two fresh sessions: every delivery matches (status, decision,
  reason codes, matched rules, actions, balance and facts), including the
  out-of-order wave. Replayed again with the live LLM cross-check enabled: all
  match; one transient 429 fell back to the second model.
- Live Groq smoke (`scripts/groq_smoke.py`): 14/14 rule texts compiled by the LLM
  are semantically equal to the deterministic parser (7 qwen, 7 gpt-oss-120b;
  mean 1.65 s, max 2.82 s; two transient 429s recovered by retry/fallback).
- Load: 5 sessions x 30 concurrent transfers, wall 0.24 s, max latency 0.21 s,
  exactly 20 approvals and 10 `INSUFFICIENT_FUNDS` per session (no overdraw).
- Cold start to first `/health`: ~0.65 s; resident memory after the load run ~64 MB.
- Fresh venv: `pip install -r requirements.txt` then `uvicorn app.main:app`
  serves `/health` and passes the Night 0 replay.
- Production (https://ruet-hackathon.onrender.com): Night 0 replay matches every
  field for two fresh sessions; 5 bursts of 10 concurrent requests all returned
  200, max latency 0.27 s.

## Known risks

- The LLM compiler cannot be exercised locally without `GROQ_API_KEY`; the
  deterministic parser is tested against Night 0 and a broad paraphrase suite.
- Render free instances sleep after 15 minutes; an external pinger on `/health`
  every ~5 minutes is recommended for the 48-hour evaluation window.
