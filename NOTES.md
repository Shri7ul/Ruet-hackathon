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
- The deterministic compiler covers the desk's published phrasings; the Groq LLM
  compiler is the fallback for anything it cannot parse, and a second opinion when
  the deterministic parse contains an `unknown.*` fact (a possible missed phrase).
  This keeps the service working without an API key and saves free-tier rate limits.

## Verification (local, single worker)

- `pytest -q`: 159 passed.
- Night 0 replay, two fresh sessions: every delivery matches (status, decision,
  reason codes, matched rules, actions, balance and facts), including the
  out-of-order wave.
- Load: 5 sessions x 30 concurrent transfers, wall 0.24 s, max latency 0.21 s,
  exactly 20 approvals and 10 `INSUFFICIENT_FUNDS` per session (no overdraw).
- Cold start to first `/health`: ~0.65 s; resident memory after the load run ~64 MB.

## Known risks

- The LLM compiler cannot be exercised locally without `GROQ_API_KEY`; the
  deterministic parser is tested against Night 0 and a broad paraphrase suite.
- Render free instances sleep after 15 minutes; an external pinger on `/health`
  every ~5 minutes is recommended for the 48-hour evaluation window.
