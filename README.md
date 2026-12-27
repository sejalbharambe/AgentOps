# AgentOps — AI Agent Monitoring & Observability

**Monitor every move your AI agents make.**

AgentOps watches AI agents you build anywhere (Python SDK or HTTP API) and shows every execution in one dashboard: inputs, outputs, LLM/tool timeline, status, duration, token usage, estimated cost and errors.

> AgentOps does **not** create agents and does not claim automatic integration with platforms that don't expose a supported integration (e.g. ChatGPT custom GPTs). It monitors externally-built agents that send telemetry via our SDK/HTTP API.

## Architecture

| Layer | Tech |
|---|---|
| Frontend | Next.js 14 · TypeScript · Tailwind CSS · shadcn/ui-style components · Recharts · Lucide |
| Backend | Python · FastAPI · REST |
| Database | PostgreSQL on Supabase in production (SQLite zero-config locally; same SQLAlchemy models) |
| Auth | Supabase Auth when configured; built-in email/password accounts otherwise (backend accepts both) |
| Agent integration | Python SDK (`sdk/`) + HTTP ingestion API |
| Deployment | Vercel (frontend) · Render (backend, see `render.yaml`) · Supabase (DB/auth) |

```
frontend/          Next.js app (landing, auth, dashboard, agents, connect, executions, settings)
backend/           FastAPI service (app/main.py, models, security, pricing) + tests
sdk/agentops_sdk/  Python SDK
examples/          Sample agent (live OpenAI when OPENAI_API_KEY set; --demo otherwise)
supabase/          SQL migration with RLS policies
```

## Quick start (local)

Backend:

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp ../.env.example .env   # optional; defaults work (SQLite + local auth)
uvicorn app.main:app --host 0.0.0.0 --port 8000
# API docs: http://localhost:8000/docs
```

Frontend (new terminal):

```bash
cd frontend
npm install
API_INTERNAL_URL=http://127.0.0.1:8000 npm run dev
# http://localhost:3000  — sign up, then Connect Agent
```

The browser only calls relative `/api/v1/...`; Next.js proxies to the backend server-side, so no CORS/localhost issues.

## The user journey

1. Sign up → **Connect Agent** → create/select a project.
2. Register an agent (or let the SDK auto-register by name on first trace).
3. Generate an ingestion API key (`ao_live_…`). It's shown **once**; only its SHA-256 hash is stored. Rotate/revoke anytime in Settings.
4. Wrap your agent:

```python
from agentops_sdk import AgentOps

client = AgentOps(api_key="ao_live_...", endpoint="http://localhost:8000", redact=True)

with client.trace(agent_name="Customer Support Agent", input="Where is my order?") as ex:
    result = run_my_existing_agent("Where is my order?")
    ex.set_output(result)
# exceptions inside the trace are recorded as failed executions and re-raised
```

`pip install -e sdk/` installs the SDK locally. Record more detail with `ex.record_llm_call(model=..., prompt_tokens=..., completion_tokens=...)`, `ex.record_tool_call(name, input=..., output=...)`, `ex.record_error(...)`. These legacy calls remain fully supported.

**Phase 2 nested spans** — `client.trace("Research Task")` accepts a positional trace name, and `trace.span(...)` records nested operations shown in the **Traces** waterfall explorer:

```python
with client.trace("Research Task") as trace:
    with trace.span("Search Web", span_type="tool") as search:
        results = search_the_web("AI companies")
        search.set_output({"results": 3})
        with trace.span("HTTP GET", span_type="http"):
            fetch_page(...)
    with trace.span("Generate Summary", span_type="llm") as llm:
        llm.set_model_usage(model="gpt-4o-mini", prompt_tokens=120, completion_tokens=40)
        llm.set_output(summarise(results))
```

Spans may arrive out of order (children before parents are adopted when parents land), are deduplicated by client span ID, and are mirrored to the classic execution timeline (`span:<id>` events). Legacy events likewise mirror to spans, so old and new instrumentation populate both views.

5. Or click **Send test event** on the Connect page to verify recording (labelled `dashboard_test` — never presented as a real AI response).
6. Executions appear on the Overview dashboard (real aggregates only; empty accounts get an onboarding state), in the searchable Executions list, and with full timelines on the detail page.

Sample agent: `python examples/sample_agent.py "Where is my order?"` needs `AGENTOPS_API_KEY`; live LLM replies additionally need `OPENAI_API_KEY`. With `--demo` it sends a clearly-labelled demo trace and says so.

## API

Interactive docs at `/docs` when running. Key endpoints:

- Auth: `POST /api/v1/auth/signup`, `POST /api/v1/auth/login`, `GET/PATCH /api/v1/me`, `POST /api/v1/me/password`
- Projects: `POST/GET /api/v1/projects`, `PATCH/DELETE /api/v1/projects/{id}`
- Agents: `POST/GET /api/v1/agents`, `GET/PATCH/DELETE /api/v1/agents/{id}`
- Keys: `POST/GET /api/v1/projects/{id}/api-keys`, `POST .../{key_id}/revoke|rotate`
- Ingestion (API-key auth): `POST /api/v1/ingest/executions`, `POST /api/v1/ingest/executions/{id}/events`, `POST /api/v1/ingest/events`, `POST /api/v1/ingest/executions/{id}/complete`
- Traces (API-key auth): `POST /api/v1/ingest/traces`, `POST /api/v1/ingest/traces/{trace_id}/spans`, `POST /api/v1/ingest/traces/{trace_id}/complete`
- OpenTelemetry (API-key auth, OTLP/JSON subset): `POST /api/v1/ingest/otlp/traces` — see [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) for the exact supported-field mapping and limitations (no protobuf/metrics/logs)
- Reads: `GET /api/v1/executions` (filters: agent, status, search, date range, `trace_id`, `model`, span type, `has_error`), `GET /api/v1/executions/{id}`
- Traces (dashboard auth): `GET /api/v1/traces` (filters: project, agent, status, search, date range), `GET /api/v1/traces/{id}` (nested spans with depth), `GET /api/v1/spans/{id}`
- Analytics: `GET /api/v1/analytics/overview?project_id=&days=14` (or `date_from`/`date_to`; hourly buckets ≤48h, daily otherwise), `GET /api/v1/agents/{id}/analytics?days=|date_from&date_to`, `GET /api/v1/analytics/agents/compare?agent_ids=a,b&days=14` (max 10 agents)
- Alerts: `POST/GET/PATCH/DELETE /api/v1/projects/{id}/alert-rules`, `PATCH/DELETE /api/v1/alert-rules/{id}`, `GET /api/v1/alerts`, `GET /api/v1/alerts/unread-count`, `PATCH /api/v1/alerts/{id}/read`, `POST /api/v1/alerts/read-all`, `GET/PATCH /api/v1/notification-preferences`
- `POST /api/v1/projects/{id}/test-event` (dashboard-authenticated), `GET /health`, `GET /api/v1/pricing`

Security: hashed API keys (shown once), project-level authorization on every read/write, PBKDF2 password hashing, request-size limits enforced on actual streamed bytes (1 MB ingest / 256 KB other), separate rate-limit buckets per category **and** identity (auth by IP, ingest by API-key hash, API by token hash/IP; 20/600/300 per minute, 429 with `Retry-After`), safe error messages, structured logs that never include headers/bodies/keys, and optional SDK redaction. Ingestion is idempotent (`client_execution_id`/`client_event_id`) and enforces a state machine (no events/completion after completion → 409). Costs are **estimates** from configurable list pricing (`backend/app/pricing.json` or `PRICING_JSON`); token/cost show “Unavailable” when not reported — never fabricated.

### Rate limiting & Redis

Limits are in-memory per backend instance by default (local dev). Set `REDIS_URL` in production and counters are shared in Redis across all instances — `/health` reports `rate_limiter: "memory" | "redis"` so you can confirm which mode is active. If Redis is unreachable the limiter fails open and logs a warning (availability tradeoff). Tune via `RATE_LIMIT_AUTH`, `RATE_LIMIT_INGEST`, `RATE_LIMIT_API`. `TRUST_PROXY_HEADERS=true` only if your proxy strips client-supplied `X-Forwarded-For`.

### Authentication in production

Production (`ENVIRONMENT=production`) uses **Supabase Auth only**: local evaluation auth is off unless `ALLOW_LOCAL_AUTH=true` is explicitly set (and then `AUTH_SECRET` must be ≥32 random chars). Supabase JWTs are verified against the project JWKS (`SUPABASE_URL` → RS256/ES256) or the legacy HS256 secret, with issuer/audience/expiry validated. The backend refuses to start in production with a wildcard CORS origin or SQLite `DATABASE_URL`. Full checklist: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md); audit details: [docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md).

### API key lifecycle

Create (shown once, SHA-256 hash stored) → use server-side only → revoke (immediate) or rotate (old key revoked instantly, new key shown once) from Settings. Keys are scoped to one project, cannot authenticate dashboard users, and dashboard JWTs cannot ingest. Never log or commit keys.

### Alerts (Phase 2)

Rules are evaluated by the backend on ingested data — project-wide or scoped to one agent — for: `execution_failure`, `consecutive_failures` (`threshold_count`), `duration_above` (threshold in **ms** via API; the UI asks in seconds), `cost_above` (USD, estimated cost), `tokens_above` (count), and `agent_inactivity` (threshold in **hours** without telemetry). Each rule has a severity and a cooldown; alerts are deduplicated per execution/rule (`(rule_id, dedupe_key)`) and suppressed during cooldown, so a failing agent cannot flood the notification center. Alerts appear in **Alerts** (mark read / read-all, severity filter, deep links to execution and agent). Agent inactivity is evaluated lazily when alerts are listed, and additionally by a background thread when `ALERT_EVALUATION_INTERVAL_SECONDS > 0`.

Email is **SMTP-only and honest**: when `SMTP_HOST` is unset, email-enabled rules record `email_status="not_configured"` and nothing pretends to have been sent; in-app alerts always work. With SMTP configured, delivery attempts set `email_status` to `sent`, `failed`, or `skipped` (email disabled on the rule — user preference takes precedence). Cost/token rules never fire on unavailable data (unknown model pricing → no cost alert).

Agent status (`active`/`idle`/`inactive`) is derived from telemetry recency only (`AGENT_ACTIVE_MINUTES` default 5, `AGENT_IDLE_MINUTES` default 1440) — registration alone never makes an agent look active.

### Sensitive data & redaction limitations

Inputs/outputs may contain confidential information. The SDK's `redact=True` scrubs emails, card-like numbers, `ao_live_` keys, AWS `AKIA…` keys, `sk-…` secrets, JWTs, bearer tokens, and `key=value` credential patterns — but automated redaction is **best-effort and incomplete**: it cannot reliably detect free-text secrets, encoded/obfuscated data, or context-dependent sensitivity. Do not send data you must not store; review your data-handling policy and retention needs before enabling ingestion for sensitive agents. Backend logs never include request bodies, tokens, or keys.

## Supabase setup

1. Create a Supabase project; apply `supabase/migrations/001_init.sql` (tables + RLS: users only access their own projects' data), then `002_hardening.sql` (idempotency columns + indexes), then `003_phase2.sql` (traces, spans, alert rules/alerts, notification preferences, `agents.integration_type`, trace backfill for existing executions).
2. Backend (Render): `ENVIRONMENT=production`, `DATABASE_URL` = Postgres connection string, `SUPABASE_URL` (enables JWKS verification of Supabase session tokens; set `SUPABASE_JWT_SECRET` only for legacy HS256 projects), explicit `FRONTEND_ORIGINS`, and optionally `REDIS_URL` for distributed rate limiting.
3. Frontend (Vercel): `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY` — the web app then uses Supabase Auth; otherwise it uses local API accounts. `API_INTERNAL_URL` = your Render API URL.
4. Frontend on Vercel: framework Next.js, root `frontend/`. Backend on Render: use the included `render.yaml` (root `backend/`).

Without Supabase configured everything still runs end-to-end on SQLite + local accounts — handy for evaluation, but use Supabase/Postgres + a strong `AUTH_SECRET` in production.

## Tests

```bash
cd backend && python -m pytest tests/ -q   # 82 tests: journey, auth, cross-user isolation,
                                           # API-key lifecycle, ingestion, rate limiting, SDKs,
                                           # Phase 2 tracing/analytics/alerts, Phase 3 OTLP,
                                           # Phase 4 orgs/limits/Stripe webhooks/retention,
                                           # Phase 5 anomalies/insights/health/cost/AI-redaction
cd sdk-js && npm install && npm test       # 9 JS SDK unit tests (node:test, fake transport)
```

## Integrations (Phase 3)

Four ways to connect an externally-built agent — full guide in [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md):

- **Python SDK** (`sdk/`): `client.trace(...)` + nested `trace.span(...)`, legacy-compatible.
- **JavaScript/TypeScript SDK** (`sdk-js/`, zero runtime deps, Node ≥ 18): `new AgentOps({ apiKey })`, callback or manual traces, retries/timeouts, offline buffering + `flush()`, optional redaction; telemetry failures never crash your agent unless `strict`.
- **HTTP API**: trace/span/complete endpoints with idempotent client IDs (see `examples/http_example.py`).
- **OpenTelemetry**: OTLP/JSON subset at `POST /api/v1/ingest/otlp/traces` (documented mapping + limits; protobuf/metrics/logs not supported).

Runnable samples: `examples/sample_agent.py`, `examples/node_sample.mjs`, `examples/typescript_sample.ts`, `examples/http_example.py`, `examples/otel_example.py`. The **Connect Agent** page now offers all four integrations with setup/env/code copy blocks and a labelled test event per integration.

## Honest MVP limits

- Local auth fallback exists so the product runs with zero config; Supabase Auth is the production path, and local auth is disabled by default in production (see above).
- Rate limiting is in-memory per process unless `REDIS_URL` is set; with Redis it is distributed (tested with fakeredis — exercise your real Redis multi-instance before relying on it at scale). The Redis limiter fails open if Redis is unreachable.
- Pricing lives in `backend/app/pricing.json` (overridable via `PRICING_JSON`); unknown models show cost as Unavailable.
- Automated redaction is pattern-based and incomplete (see above).
- No automatic integration with ChatGPT custom GPTs/skills or similar closed platforms.
- OpenTelemetry support is an OTLP/JSON subset (traces only): no protobuf encoding, metrics, logs, sampling, or collector deployment. Unsupported fields are ignored or rejected with `422`, never silently invented.
- Alert email requires self-configured SMTP (`SMTP_*`); there is no hosted email provider, SMS, Slack, or webhook delivery.
- Comparison values that were never reported (tokens for agents that don't send usage, costs for unpriced models) show “Unavailable” — they are not borrowed across agents.
- See [docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md) for the full Phase 1.5 findings list and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for the production checklist and troubleshooting guide.

## SaaS readiness (Phase 4)

- **Organizations**: every user gets a personal organization at signup (existing users backfilled); create more, invite members (owner/admin/member) with single-use hashed tokens, and scope projects with `organization_id`. Personal projects and membership access keep working.
- **Plans & usage limits**: Free/Pro/Team with configurable limits (`PLANS_JSON`). Usage (executions, traces, spans, reported tokens, ingestion bytes, API requests) is calculated from stored telemetry per billing period. At a limit, new trace creation returns `402 usage_limit_exceeded` (started traces still complete; `warn` policy accepts + reports). See **Billing & Usage** in the dashboard.
- **Stripe billing**: checkout sessions, billing portal, and signature-verified, idempotent webhooks that are the *only* thing that changes plan/status. Without Stripe env vars, billing is honestly unconfigured (503 + disabled UI) while limits still enforce. Prices are never hardcoded. Setup: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) Phase 4 notes.
- **Retention**: `cd backend && python -m scripts.retention --days N` deletes telemetry older than the window (org/billing records untouched).

## Advanced intelligence (Phase 5)

Deterministic, telemetry-grounded intelligence — no LLM required:

- **Anomaly detection** (Insights → Anomalies): failure-rate spikes, duration/token/cost shifts, volume drops, tool-failure jumps, repeated-error concentration, and model-mix changes, each comparing a recent window against an equal-length baseline with minimum-sample guards (default 20 executions per window) and mean+2σ/≥25% thresholds. Findings are deduplicated, dismissible, and carry their measured evidence.
- **Insights**: plain-language explanations of measured changes (failure trends, latency vs history, dominant tools/models, failed-execution spend) labelled `measured` or `estimate` (list-pricing), with evidence expandable in the UI.
- **Agent health score** (0–100): documented weighted factors (success rate 40, latency/token/cost trends 20 each) renormalized over measurable ones; below 10 executions the agent shows "Insufficient data" with no score. Snapshots record history.
- **Cost Intelligence**: total/per-agent/per-model/per-LLM-operation estimated costs, expensive traces & spans, daily cost series, and recommendations whose savings are shown only when defensible (failed spend = labelled upper bound; model-swap estimates assume identical token counts and demand your own quality evaluation). Unpriced models stay "Unavailable".
- **Performance intelligence & trends**: slowest/repeated-slow operations, failure hotspots, LLM latency by model, and equal-window historical comparisons (24h/7d/30d/custom) that disclose when a comparison lacks enough baseline data.
- **Optional AI explanations**: set `AI_PROVIDER=openai` + `AI_API_KEY` to enable "Explain with AI" on insights. Only numeric evidence is sent (redacted, no raw inputs/outputs), clearly labelled, and the platform is fully functional without it.

Evaluation runs lazily on dashboard reads, via `POST /api/v1/intelligence/evaluate`, or on a schedule (`INTELLIGENCE_EVALUATION_INTERVAL_SECONDS`). Methodology, thresholds, and limitations: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) Phase 5 notes.
