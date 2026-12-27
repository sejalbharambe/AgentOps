# AgentOps — Production Deployment Checklist

No production account was modified while preparing this; follow these steps
with your own credentials when ready.

## 0. Prerequisites

- Supabase project (Postgres + Auth)
- Render account (backend) — or any Python host running `uvicorn app.main:app`
- Optional but recommended: Redis (Render Key Value / Upstash) for distributed rate limiting
- Vercel account (frontend)

## 1. Database (Supabase)

1. In the Supabase SQL editor (or `supabase db push`), apply in order:
   - `supabase/migrations/001_init.sql` — tables, indexes, RLS policies
   - `supabase/migrations/002_hardening.sql` — idempotency columns + indexes
   - `supabase/migrations/003_phase2.sql` — traces/spans/alert_rules/alerts/notification_preferences, `agents.integration_type`, `spans.parent_client_span_id`, trace backfill (additive; existing executions get a trace)
2. Verify RLS is enabled (`select tablename, rowlevelsecurity from pg_tables where schemaname='public';` — all `true`).
3. Backups: enable Supabase PITR/backup add-on for your tier; take a manual snapshot before migrations. Test restore on a scratch project once.
4. Note the Postgres connection string (Project Settings → Database). Keep it secret; backend only.

## 2. Backend (Render)

Use the included `render.yaml` (root dir `backend/`) or configure manually:

| Env var | Value |
|---|---|
| `ENVIRONMENT` | `production` |
| `DATABASE_URL` | Supabase Postgres connection string |
| `SUPABASE_URL` | `https://<ref>.supabase.co` (enables JWKS verification) |
| `SUPABASE_JWT_SECRET` | only for legacy HS256 projects; leave empty for JWKS projects |
| `FRONTEND_ORIGINS` | `https://<your-frontend-domain>` (explicit list; `*` is refused in production) |
| `ALLOW_LOCAL_AUTH` | leave unset/false (local auth off; Supabase Auth only) |
| `AUTH_SECRET` | not needed when local auth is off; if you opt into local auth, ≥32 random chars |
| `REDIS_URL` | Redis URL for distributed rate limiting across instances (recommended if you scale backend horizontally) |
| `RATE_LIMIT_AUTH` / `RATE_LIMIT_INGEST` / `RATE_LIMIT_API` | optional overrides (defaults 20 / 600 / 300 per minute) |
| `TRUST_PROXY_HEADERS` | `true` only if your proxy strips client-supplied `X-Forwarded-For` |
| `SENTRY_DSN` | optional error reporting |

Build: `pip install -r requirements.txt` · Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT` · Health check path: `/health`.

> Without `REDIS_URL`, rate limits are per-instance memory counters. That is
> correct for a single instance and **not** distributed — the `/health`
> endpoint reports `rate_limiter: "memory" | "redis"` so you can confirm.

## 3. Frontend (Vercel)

Root directory `frontend/`, framework Next.js. Environment variables
(set **before** build — `NEXT_PUBLIC_*` are baked in at build time):

| Env var | Value |
|---|---|
| `NEXT_PUBLIC_SUPABASE_URL` | Supabase project URL |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | anon/public key (safe to expose; RLS protects data) |
| `API_INTERNAL_URL` | deployed backend origin, e.g. `https://agentops-api.onrender.com` (server-side only proxy target; never `NEXT_PUBLIC_`) |

Notes:

- The browser calls relative `/api/v1/...`; Next.js proxies server-side to `API_INTERNAL_URL`. Never expose `SUPABASE_JWT_SECRET`, `DATABASE_URL`, or `AUTH_SECRET` to the frontend.
- Supabase Auth redirect URLs: add your Vercel domain (and `localhost:3000` for dev) under Authentication → URL Configuration.
- Security headers are set in `next.config.mjs`. Before enabling a strict CSP, test it against Supabase auth redirects and Recharts inline styles in a preview deployment.

## 4. Verify after deploy

1. `GET /health` → `database: "ok"`, `auth.local_auth_enabled: false`, expected `rate_limiter`.
2. Sign up via Supabase Auth → log in → dashboard loads (identity comes from the verified Supabase `sub`).
3. Create project + agent + API key; run the Python SDK (`pip install agentops-sdk`, `AGENTOPS_ENDPOINT=<backend>`) → execution appears with timeline in the dashboard.
4. Cross-user spot-check: a second account must get 404 for the first account's project/agent/execution IDs.
5. Revoke the key → ingestion returns 401 immediately; rotate → old key 401, new key works.
6. Confirm logs show `request_id` lines and never contain keys/tokens (check Render logs after the above).

## 5. Rollback

- Frontend: Vercel instant rollback to previous deployment.
- Backend: Render redeploy previous commit.
- Database: migrations 001/002/003 are additive (new tables/nullable columns/indexes); rolling back code does not require a DB downgrade. Snapshot before migrating (see §1.3).

## Phase 2 notes

- Optional env: `AGENT_ACTIVE_MINUTES` / `AGENT_IDLE_MINUTES` (agent status from telemetry), `ALERT_EVALUATION_INTERVAL_SECONDS` (>0 enables background inactivity evaluation; 0 = lazy on alert reads), and `SMTP_HOST/PORT/USER/PASSWORD/FROM/TLS`. Without `SMTP_HOST`, email-enabled alert rules record `email_status="not_configured"` and in-app alerts still work — never claims delivery.
- Local SQLite development: startup backfills traces for existing executions and adds new columns automatically (`ensure_added_columns`); no manual migration needed locally.

## Phase 3 notes

- No new database migration: the OpenTelemetry endpoint (`POST /api/v1/ingest/otlp/traces`, OTLP/JSON subset) and the JS/TS SDK write into the Phase 2 trace/span tables. See `docs/INTEGRATIONS.md`.
- The OTLP endpoint is delta-free and stateless (safe behind multiple instances); replays dedupe by span ID. External collectors are not bundled — point your own OTLP/JSON exporter at the endpoint if you use one.
- Publish `sdk-js/` to npm yourself when ready (`cd sdk-js && npm run build && npm publish`); it has zero runtime dependencies and `typescript` is a devDependency only.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| Backend exits on boot with configuration error | Production guard rails: check `FRONTEND_ORIGINS`, SQLite `DATABASE_URL`, or weak `AUTH_SECRET` with local auth on (see startup log). |
| 401 on every dashboard request | Frontend/backend auth-mode mismatch: if `NEXT_PUBLIC_SUPABASE_*` set, backend needs `SUPABASE_URL` (JWKS) or `SUPABASE_JWT_SECRET`; check token `iss`/`aud` match your project. |
| 403 "Local authentication is disabled" | Expected in production — use Supabase Auth, or explicitly set `ALLOW_LOCAL_AUTH=true` with a strong `AUTH_SECRET`. |
| Ingestion 401 with a fresh key | Key revoked/rotated, wrong project key, or key sent without `ao_live_` prefix; dashboard JWTs cannot ingest. |
| 429s earlier than expected | Per-identity buckets; check `X-RateLimit-*` headers and that `TRUST_PROXY_HEADERS` matches your proxy setup. Behind a proxy with it off, all auth traffic shares the proxy IP bucket. |
| Executions stuck "running" | Agent never called complete / crashed hard (SIGKILL). SDK retries are bounded; check `client.last_error` / `on_error` in agent logs. |
| Cost shows "Unavailable" | Model not in `backend/app/pricing.json` (or provider didn't return token usage). Add the model's per-1M pricing or set `PRICING_JSON`. |
| Alert email_status "not_configured" | Expected without SMTP: set `SMTP_HOST` (and usually `SMTP_PORT/USER/PASSWORD/FROM`), or the rule/user preference has email disabled (`skipped`). In-app alert still delivered. |
| Alert not firing for cost/token rule | Rule only fires on reported, priced data — unknown model pricing or missing tokens means "Unavailable", never an invented threshold breach. Check agent scope and cooldown. |
| Agent shows "inactive" right after registering | Correct: status derives from telemetry recency (`AGENT_ACTIVE_MINUTES`), never registration. Send a real trace from the agent. |

---

## Phase 4 notes (organizations, plans, usage limits, Stripe billing, retention)

### Migration 004 (additive)
Run `supabase/migrations/004_phase4.sql` in order after 001–003 (Supabase SQL editor or `psql`). It creates `organizations`, `organization_members`, `organization_invitations`, `subscriptions`, `stripe_events`, `api_request_counters`; adds `projects.organization_id` (nullable) and `executions.ingest_bytes`; backfills a personal organization + owner membership + Free subscription for every existing user; widens `owns_project()` so organization members see shared projects. No data is deleted; rolling back code does not require a DB downgrade (new tables are simply unused). Snapshot before migrating (§1.3).

New/changed env vars (see `.env.example` / `render.yaml`):
- `PLANS_JSON` — optional overrides like `{"free":{"executions":20000}}` (plan → metric → limit). Invalid JSON falls back to defaults; unknown plans/metrics are ignored.
- `USAGE_LIMIT_POLICY=block|warn` — at a plan limit, `block` rejects NEW trace/execution creation with HTTP 402 (clear JSON body: code/metric/plan/limit/used/policy/message). Already-started traces still accept spans/completion; exact replays are never blocked; existing API keys keep working for dashboard/other endpoints. `warn` accepts everything and reports overage in Billing & Usage. `USAGE_GRACE_PERCENT` adds headroom (e.g. 10 = 10% over).
- Stripe (optional): `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_PRO`, `STRIPE_PRICE_TEAM`, optional `STRIPE_SUCCESS_URL`/`STRIPE_CANCEL_URL`/`STRIPE_PORTAL_RETURN_URL`. **Billing is live only when these are set.** Without them checkout/portal return 503 `billing_not_configured` and the UI says so — plan limits are enforced either way. Prices are never hardcoded; they live in Stripe.
- `DATA_RETENTION_DAYS` — retention window for telemetry (0 = disabled).

### Stripe setup (when you're ready to charge)
1. In Stripe, create Products/Prices for Pro and Team; copy the Price IDs into `STRIPE_PRICE_PRO` / `STRIPE_PRICE_TEAM` (never commit secrets).
2. Set `STRIPE_SECRET_KEY` (use a restricted key if preferred) and `STRIPE_WEBHOOK_SECRET`.
3. Add a webhook endpoint: `https://<your-backend>/api/v1/billing/webhook` with events `customer.subscription.created/updated/deleted`, `checkout.session.completed`, `invoice.payment_failed`.
4. Test with Stripe CLI: `stripe listen --forward-to localhost:8000/api/v1/billing/webhook`, then run a checkout. Watch `stripe_events` — duplicate events are idempotent (always 200 with `duplicate: true`).
Important: only verified webhooks change plan/status. A successful checkout redirect changes nothing by itself.

### Usage metering definitions (what the counters mean)
- **executions/traces/spans**: rows created in the billing period (subscription period when Stripe sets one, else UTC calendar month).
- **tokens**: sum of *reported* prompt+completion tokens only; traces that never reported tokens count 0 (`tokens_reported` flag distinguishes "none reported" from "reported 0").
- **ingest_bytes**: HTTP body bytes of accepted trace/execution *creation* payloads (OTEL: split across newly created traces in the batch).
- **api_requests**: authenticated ingestion calls per day (one per `X-API-Key` request, including requests later rejected for limits — they were authenticated API calls).

### Retention (scheduled job)
`cd backend && python -m scripts.retention --days 90` (or set `DATA_RETENTION_DAYS` and run without flags). Deletes executions older than the window with their events/traces/spans/alerts, plus stale daily API counters. Organization/subscription/billing records are never touched. Schedule it with cron/Render Cron Job; it refuses to run with a non-positive day count.

### Organizations & invitations
Every user gets a personal organization at signup (existing users are backfilled). Projects optionally carry `organization_id`; members (owner/admin/member) can access org projects. Invitation tokens are shown once, stored only as SHA-256 hashes, expire in 7 days, and are single-use. Invitation *email delivery* is not wired — share the token securely out-of-band (UI says this).

### Known limitations (Phase 4)
- Usage at limits counts creation-time projections; a single large batch (OTEL) may slightly overshoot a span/token metric — spans/completions of started traces are never rejected under `block`.
- `ingest_bytes` for executions created before Phase 4 is 0 (no history retained).
- Billing period = calendar month until Stripe webhooks set explicit period dates.
- No proration engine: plan changes take effect at the next verified webhook; use the Stripe portal for mid-cycle changes (Stripe handles proration there).

---

## Phase 5 notes (intelligence: anomalies, insights, health, cost/performance intelligence)

### Migration 005 (additive)
Run `supabase/migrations/005_phase5.sql` after 001–004. It creates only three new tables — `anomalies`, `insights`, `health_snapshots` — with project-isolated RLS policies (`owns_project()`). No existing tables are changed; rollback = redeploy prior code (tables go unused).

### How evaluation runs
- **Lazily** when you open Insights/Anomalies/agent Health (same pattern as inactivity alerts), **manually** via `POST /api/v1/intelligence/evaluate` (optional `{agent_id}`), or **in the background** when `INTELLIGENCE_EVALUATION_INTERVAL_SECONDS > 0`.
- Findings are **deduplicated** by a key of agent + detector/category + observation-window date: re-evaluating never duplicates an open finding, and a dismissed finding stays dismissed for its window. Health snapshots are throttled to at most one per agent per hour.

### Detection methodology (deterministic — no LLM involved)
Each detector compares a recent window (`ANOMALY_CURRENT_DAYS`, default 7d) with an **equal-length preceding baseline** and requires `ANOMALY_MIN_SAMPLES` (default 20) executions in both. Metric detectors (duration/tokens/cost) additionally require mean + 2σ **and** ≥25% relative change, so noise doesn't fire. Detectors: failure-rate spike (≥15pp and ≥1.5×), duration/tokens/cost shifts, volume drop (≥40%), tool-failure rate jump, repeated-error concentration (same normalized error ≥5 times and ≥40% of failures), model-mix shift. Severity is assigned from the measured size of the deviation. Agents under the sample thresholds are listed as *insufficient data*, never flagged speculatively.

**Health score (0–100)** = weighted mean of measurable factors, renormalized: success rate (40, core — required), latency trend (20), token trend (20), cost trend (20; trends compare the last `HEALTH_WINDOW_DAYS` with the previous equal window; 100 = no increase, decreasing linearly with relative increase). Below `HEALTH_MIN_EXECUTIONS` (default 10) the status is `insufficient_data` with **no score**. Every factor's measured values and weight are returned/displayed.

**Cost intelligence** uses only stored `estimated_cost` (list pricing via `PRICING_JSON`). Unpriced models are counted under `unpriced_executions` and excluded from cost totals — never estimated. Savings figures appear only when defensible: failed-execution spend is labelled an *upper bound*, and model-swap figures assume identical token counts and explicitly require your own quality evaluation (AgentOps never claims a cheaper model preserves quality).

### Optional AI explanations
Set `AI_PROVIDER=openai`, `AI_API_KEY`, optionally `AI_MODEL`/`AI_BASE_URL`. The "Explain with AI" button then sends **only the finding's numeric evidence** (whitelisted keys; error text, inputs, and outputs are dropped; remaining strings are secret-redacted). Provider failures return `502 ai_unavailable` and the deterministic insight is unaffected. With no provider configured the button honestly reports unconfigured and everything else works. AI text is display-only: it never modifies telemetry or findings, and is always labelled as AI-generated.

### Known limitations (Phase 5)
- Baselines are window means/standard deviations over execution-level aggregates; heavy-tailed agents may need a higher `ANOMALY_Z_THRESHOLD`/`ANOMALY_MIN_SAMPLES` to avoid noise (both configurable).
- Dismissed findings are not re-raised within the same observation window even if conditions worsen (by design — avoids nagging duplicates).
- Health trend factors need a previous equal window with samples; newer agents score on success rate alone (renormalized, disclosed in the breakdown).
- Performance grouping uses `(span_type, name)` as reported by your instrumentation; inconsistent span names fragment the analysis.
- AI explanations depend on the configured provider's accuracy; they are never presented as verified facts.

---

## Phase 6 verification notes

- Migrations must now be applied in order **001 → 002 → 003 → 004 → 005 → 006**. `006_phase6.sql` adds only composite indexes (`executions(agent_id, started_at)`, `spans(project_id, started_at)`, `traces(agent_id, started_at)`); it is safe to run on a live database and safe to skip on rollback.
- Agent list/overview serialization is batched (`agents_out` grouped aggregates) — watch for identical response shapes; `total_tokens` is `null` (Unavailable) exactly when no tokens were ever reported, matching prior semantics.
- Full launch sequence (accounts, env, Stripe, cron, legal placeholders, smoke tests): `docs/LAUNCH_CHECKLIST.md`.
- `/privacy` and `/terms` are **drafts with bracketed placeholders** — they must be completed and legally reviewed by the operator before public launch. No legal review has occurred.
- Phase 6 security regression tests (`backend/tests/test_phase6.py`) lock in cross-user isolation on intelligence endpoints, API-key one-time-display hygiene, webhook edge cases (missing/garbage signature, malformed JSON with valid signature), production CORS wildcard rejection, and owner-only organization deletion. This is an in-repo review, not an independent penetration test.
