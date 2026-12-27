# AgentOps — Security Audit (Phase 1.5)

Prioritized findings from the Phase 1.5 audit, with the resolution implemented
in this phase. Statuses use: **Fixed & tested** · **Fixed, partially tested** ·
**Requires external configuration** · **Accepted limitation**.

## Critical

| # | Finding | Resolution |
|---|---|---|
| C1 | Local evaluation auth (default `AUTH_SECRET="dev-only-…"`) could be accidentally active in production; tokens signed with a known default secret. | **Fixed & tested.** `ENVIRONMENT=production` disables local auth unless `ALLOW_LOCAL_AUTH=true` is explicit; enabling it in production requires a ≥32-char non-default `AUTH_SECRET`, otherwise the process refuses to start (`config.validate_config`). Local signup/login return 403 when disabled; locally-signed tokens are not accepted. |
| C2 | Supabase JWT verification was HS256-only and checked expiry only — no issuer/audience validation, and new Supabase projects issue asymmetric (ES256/RS256) tokens via JWKS that HS256 verification would mishandle. | **Fixed & tested.** JWKS verification (RS256/ES256/ES384, cached, `kid` lookup, fail-closed) in `security._verify_jwks`; issuer `{SUPABASE_URL}/auth/v1` and audience `authenticated` enforced for all Supabase tokens; legacy HS256 path kept with the same claim checks. Unit tests cover valid RS256, wrong aud/iss, expired, unknown kid, and `alg=none`. |

## High

| # | Finding | Resolution |
|---|---|---|
| H1 | Rate limiter shared buckets across endpoint groups (fixed in Phase 1 iteration, but still per-process in-memory with identity = IP only). | **Fixed & tested.** Separate counters by category (`auth`/`ingest`/`api`) **and** identity (IP for auth, API-key hash for ingest, token hash/IP for api). Pluggable storage: in-memory locally, **Redis when `REDIS_URL` is set** — counters shared across instances (tested with fakeredis simulating two instances). 429 responses include `Retry-After`, `X-RateLimit-*`, and a `request_id`. Fails open (with a loud warning) if Redis is unreachable — see Limitations. |
| H2 | CORS defaulted to `FRONTEND_ORIGINS=*` while `allow_credentials=True`. | **Fixed & tested.** Default is now `http://localhost:3000`; production startup fails if origins are `*` or unset. |
| H3 | Body-size limit trusted the `Content-Length` header (absent/chunked/spoofed requests bypassed it). | **Fixed & tested.** Middleware counts actual streamed bytes (1 MB ingest / 256 KB other) and returns 413; body is cached for handlers via the ASGI scope. |
| H4 | No idempotency on ingestion: SDK retries (or double-submits) created duplicate executions/events. | **Fixed & tested.** Optional `client_execution_id` / `client_event_id` (SDK generates them; unique constraints per project/execution in DB + migration 002). Replays return the original record (HTTP 200 + `deduplicated`). |
| H5 | No execution state machine: completed executions could be re-completed or receive late events. | **Fixed & tested.** Second `complete` → 409; new events after completion → 409 (idempotent replays still 200). `completed_at < started_at` → 422. |
| H6 | Ingestion validation was loose (negative tokens/durations, arbitrary status strings, implausible timestamps accepted). | **Fixed & tested.** Pydantic constraints (enums, ranges, lengths, event-type pattern, max 500 embedded events) and timestamp plausibility checks (2000-01-01 … +24h) → 422. |

## Medium

| # | Finding | Resolution |
|---|---|---|
| M1 | SDK had no retries/backoff, `__exit__` skipped completion when the initial create failed, and failures were silent. | **Fixed & tested.** Bounded retries with exponential backoff + jitter for transient errors only (no retry on non-429 4xx); configurable `max_retries`/`retry_backoff`/`timeout`; `client.last_error` + optional `on_error` diagnostics; `dropped_events` counter; one-shot fallback payload on exit; thread-safe sends via lock; `flush()` for buffered events. |
| M2 | No unified error handling: unhandled exceptions could leak stack traces (depending on server settings); no request correlation. | **Fixed & tested.** Global exception handler returns a generic 500 JSON with `request_id` (details logged server-side only). Every response carries `X-Request-ID`; access logs include method/path/status/duration and **never** headers, bodies, tokens or keys. Optional Sentry hook via `SENTRY_DSN`. |
| M3 | `/health` reported only static data. | **Fixed.** Reports live DB connectivity (`SELECT 1`), environment, and coarse feature flags (auth mode, limiter type) — no connection strings or secrets. |
| M4 | `agent_map` in list/analytics loaded **all** agents in the database to resolve names. | **Fixed & tested.** Scoped to the requesting user's projects. |
| M5 | API-key lookup compared hashes via DB equality only. | **Fixed.** Defence-in-depth `hmac.compare_digest` via `api_key_matches`; keys must carry the `ao_live_` prefix; user JWTs are rejected for ingestion and API keys are rejected for dashboard auth (both tested). |
| M6 | Pricing was hard-coded in Python. | **Fixed.** Pricing moved to `backend/app/pricing.json`, overridable by `PRICING_JSON`; unknown models → cost `null` ("Unavailable"). |
| M7 | Frontend lacked security headers. | **Fixed, partially tested.** `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, HSTS added in `next.config.mjs`. A strict CSP is deliberately deferred pending environment testing (documented in DEPLOYMENT.md). |

## Low / Accepted limitations

| # | Finding | Status |
|---|---|---|
| L1 | Rate limiting without Redis is per-process memory. | **Requires external configuration** — set `REDIS_URL` in production (Render/KeyRedis/Upstash). Code path implemented & tested with fakeredis; a real multi-instance Redis deployment was not exercised here. |
| L2 | Redis limiter fails **open** if Redis is unreachable. | **Accepted limitation** (availability tradeoff, logged loudly). Flip to fail-closed in `ratelimit.RedisLimiter.check` if your threat model prefers it. |
| L3 | Auth tokens live in `localStorage` (web) — XSS in any dependency would expose the session. | **Accepted limitation** for this MVP; Supabase's own client follows the same default. Mitigations available: httpOnly-cookie session backend (larger refactor), strict CSP, dependency auditing. |
| L4 | Automated redaction is pattern-based and incomplete by nature. | **Accepted limitation** — documented in README/SDK docstrings. Never send data you must not store. |
| L5 | SQLite convenience column migrator (`ensure_added_columns`) exists for local dev. | **Accepted** — production should use `supabase/migrations/002_hardening.sql`. |
| L6 | `TRUST_PROXY_HEADERS` defaults off; behind a proxy without it, auth rate limiting keys on the proxy IP. | **Requires external configuration** — enable only when the proxy strips client-supplied `X-Forwarded-For`. |

## Verified good in Phase 1 (re-tested, unchanged)

- Project-level authorization on every read/write (IDOR attempts → 404): projects, agents, executions, API keys, analytics, test-event, ingestion scoping.
- API keys: cryptographically random, SHA-256 hashed at rest, plaintext shown once, revocation/rotation effective immediately, plaintext never in list responses or logs.
- Passwords: PBKDF2-HMAC-SHA256 with per-password salt; constant-time verification.
- RLS policies in `001_init.sql` mirror the backend's ownership checks (defence in depth when using Supabase directly).
- No `DATABASE_URL`/secrets in frontend code; only the public Supabase anon key / URL are `NEXT_PUBLIC_*` (safe by design with RLS on).
