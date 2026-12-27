# AgentOps Integrations Guide

AgentOps observes externally-built agents. There are four supported ways to
send telemetry — pick one (they can be mixed per agent):

| Integration | Best for | Install / setup |
|---|---|---|
| Python SDK | Python agents | `pip install agentops-sdk` (or `pip install -e sdk/`) |
| JavaScript/TypeScript SDK | Node.js / TS agents | `npm install agentops-sdk` (Node ≥ 18) |
| HTTP API | Any language, proxies, scripts | `curl` / your HTTP client |
| OpenTelemetry (OTLP/JSON subset) | Existing OTEL instrumentation | Point your OTLP/JSON exporter at the endpoint below |

All four require the same credentials: a project-scoped ingestion API key
(`ao_live_…`, shown once in **Connect Agent**, hashed at rest, revocable in
Settings) sent as the `X-API-Key` header to ingestion endpoints, plus your
API base URL. Keys are server-side secrets — never ship them to browsers.

Environment variables used by the examples:

```bash
AGENTOPS_API_KEY=ao_live_...            # required, ingestion only
AGENTOPS_ENDPOINT=https://your-api      # your AgentOps API base URL
OPENAI_API_KEY=...                      # optional, only for live-LLM samples
```

## Python quickstart

```python
from agentops_sdk import AgentOps

client = AgentOps(api_key="ao_live_...", endpoint="https://your-api", redact=True)

with client.trace(agent_name="Support Agent", input="Where is my order?") as ex:
    with ex.span("track_order", span_type="tool") as tool:
        result = track_order("A-1024")          # your existing tool
        tool.set_output(result)
    with ex.span("Generate reply", span_type="llm") as llm:
        answer = run_my_agent(result)           # your existing LLM/agent code
        llm.set_model_usage(model="gpt-4o-mini", prompt_tokens=42, completion_tokens=18)
        llm.set_output(answer)
    ex.set_output(answer)
```

Legacy calls keep working unchanged: `ex.record_llm_call(...)`,
`ex.record_tool_call(name, ...)`, `ex.record_error(...)`, `ex.set_output(...)`.
Position-style traces also work: `with client.trace("Research Task") as trace:`.
Runnable sample: `examples/sample_agent.py` (`--demo` sends a clearly labelled
demo trace without an LLM key; with `OPENAI_API_KEY` it makes live calls).

## JavaScript / TypeScript quickstart

```typescript
import { AgentOps } from "agentops-sdk";

const client = new AgentOps({
  apiKey: process.env.AGENTOPS_API_KEY!,
  endpoint: process.env.AGENTOPS_ENDPOINT, // optional, defaults to http://localhost:8000
  redact: true, // optional
});

// Callback style (recommended):
await client.trace("Research Task", async (trace) => {
  await trace.span("Search Web", { spanType: "tool" }, async (span) => {
    const results = await searchWeb("AI companies"); // your code
    span.setOutput(results);
  });
  await trace.span("Generate Summary", async (span) => {
    const text = await summarise(); // your code
    span.setModelUsage({ model: "gpt-4o-mini", promptTokens: 120, completionTokens: 40 });
    span.setOutput(text);
    return text;
  });
});

// Manual style:
const trace = await client.startTrace({ agentName: "Support Agent", input: "hi" });
trace.recordToolCall("track_order", { input: { order_id: "A-1" }, output: { eta: "tomorrow" } });
await trace.complete("success");
```

Spans created inside a callback are parented to the enclosing span; use
`span.span(...)` for explicit nesting under concurrency. Host exceptions are
recorded (failed span + failed trace) and re-thrown. Telemetry failures never
crash your agent unless `strict: true`; inspect `client.lastError` /
`client.droppedEvents`, or hook `onError`. While the backend is unreachable,
traces/spans buffer in memory and `client.flush()` (also attempted on
completion) delivers them later. Runnable samples:
`examples/node_sample.mjs`, `examples/typescript_sample.ts`.

## HTTP ingestion guide

```
POST /api/v1/ingest/traces                      {agent_id|agent_name, name, status, input, client_trace_id, started_at, spans?}
POST /api/v1/ingest/traces/{trace_id}/spans     {client_span_id, parent_client_span_id, span_type, name, status, input, output, model, prompt_tokens, completion_tokens, started_at, completed_at, metadata?}
POST /api/v1/ingest/traces/{trace_id}/complete  {status, output?, error?, model?, prompt_tokens?, completion_tokens?}
```

Legacy execution endpoints (`/ingest/executions`, `/{id}/events`,
`/{id}/complete`) remain fully supported and mirror into traces/spans.
See `examples/http_example.py` for a runnable stdlib-only example.

## OpenTelemetry integration guide

**Supported subset — read this before pointing a collector at AgentOps.**
AgentOps accepts **OTLP/JSON traces only** (no protobuf, no metrics/logs):

```
POST /api/v1/ingest/otlp/traces
Header: X-API-Key: ao_live_...   Content-Type: application/json
Body:   {"resourceSpans":[{"resource":{"attributes":[...]},
                           "scopeSpans":[{"scope":{"name":...},"spans":[...]}]}]}
```

Mapping (OTLP → AgentOps):

| OTLP field | AgentOps |
|---|---|
| `traceId` (32 hex) | trace, grouped by value (`client_trace_id`) |
| `spanId` (16 hex) | span (`client_span_id`, dedupe key) |
| `parentSpanId` | parent span (child-first arrivals adopted later; unresolved parents render as roots) |
| `startTimeUnixNano` / `endTimeUnixNano` | span timestamps + duration |
| `name` | span name; root span name becomes the trace name |
| `kind` 2/3 (SERVER/CLIENT) | `http` span type (1/4/5 → `custom`, unless attributes say otherwise) |
| `status.code` 2 (ERROR) | failed span + failed trace |
| event `exception` (`exception.message`) | span `error_message` |
| attributes `model`, `gen_ai.response.model`, `gen_ai.request.model`, `llm.model_name`, `openai.model` | span model |
| attributes `prompt_tokens`/`gen_ai.usage.input_tokens`/`llm.token_count.prompt`/`input_tokens` (and completion equivalents) | token usage (rolled up to the execution) |
| attributes `agentops.input`/`input`/`gen_ai.prompt`, `agentops.output`/`output`/`gen_ai.completion.0.text` | span input/output |
| all other attributes | span metadata (verbatim) |
| resource `agentops.agent_id` | existing agent in this project (wins; ignored if not in project) |
| resource `service.name` | agent name (auto-registered on first sight) |
| resource `agentops.framework` | framework label (default `opentelemetry`) |

Rules & limits: max 1000 spans per request; invalid hex IDs / missing names /
empty payloads → `422` with the whole request rejected atomically. Replays are
safe: duplicate spans are counted (`spans_duplicate`) and never re-created.
A trace completes when its spans carry end timestamps; any ERROR span marks
the trace failed. Response: `{traces_created, spans_created, spans_duplicate, trace_ids}`.

Not supported (ignored or rejected, never silently invented): OTLP/protobuf,
metrics, logs, sampling decisions, links beyond parent links, span events
other than `exception` (kept out of metadata for now), batch files. Runnable
example: `examples/otel_example.py`.

## Authentication and API-key guide

- Keys are created per project in **Connect Agent** or **Settings**, shown
  **once**, stored only as SHA-256 hashes, and scoped to that project.
- Ingestion endpoints authenticate with `X-API-Key: ao_live_...`. Dashboard
  JWTs cannot ingest; API keys cannot call dashboard APIs.
- Revoke/rotate any time in Settings; rotation revokes the old key instantly.
- Rate limits are per-identity (key hash for ingest): `RATE_LIMIT_INGEST`
  per minute by default. `429` carries `Retry-After`.
- All reads/writes are project-isolated and ownership-checked server-side,
  regardless of which integration sent the data. Supabase deployments add
  row-level security (`owns_project()`) on top.

## Tracing and nested spans

One trace = one execution. Spans nest via `parent_client_span_id`; order of
arrival does not matter (children arriving first are adopted when their
parent lands). Span types are free-form lowercase (`llm`, `tool`, `http`,
`custom`, `error`, …) — the explorer distinguishes `llm`/`tool`/`http` and
highlights the slowest span. Only data your agent actually sends is shown;
missing tokens/cost render as **Unavailable**, and costs are estimates from
configurable list pricing (`backend/app/pricing.json` / `PRICING_JSON`).

## Error handling and retries

- Both SDKs retry transient failures (network errors, timeouts, `429`, `5xx`)
  with exponential backoff (`maxRetries`, `retryBackoffMs`/`retry_backoff`,
  `timeoutMs`/`timeout`). Other `4xx` errors are not retried.
- Idempotency: client trace/span/event IDs make retries safe — the backend
  deduplicates instead of double-recording. Completing twice → `409`.
- Telemetry failures never crash your agent (unless `strict`): they surface
  via `last_error`/`lastError`, `on_error`/`onError`, and `dropped_events`/
  `droppedEvents`. Host exceptions inside a trace are recorded as failed
  spans/executions and then re-raised to your code, unchanged.
- While offline, both SDKs buffer; call `flush()` / `client.flush()` to retry
  delivery. Buffered data lives in memory only — a process kill loses it.

## Privacy and sensitive-data redaction

Inputs/outputs you send may contain secrets or personal data. Both SDKs offer
best-effort pattern redaction (`redact=True` / `redact: true`): emails, card
numbers, `ao_live_` keys, AWS keys, `sk-…` secrets, JWTs, bearer tokens, and
`key=value` credential patterns. This is **incomplete by nature** — it cannot
reliably catch free-text secrets or encoded data. Prefer not sending data you
must not store, and review your retention policy. Backend logs never include
bodies, tokens, or keys.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `401` on ingestion | Wrong/revoked key, key from another project, or dashboard JWT used for ingest. Regenerate in Settings. |
| Trace created but spans `404` | Span posted to a trace that doesn't exist in this key's project (check the trace ID returned by create). |
| Span `409` | Trace already completed — send spans before completing, or complete with a fresh trace. |
| `422` on OTLP endpoint | Not OTLP/JSON, bad hex IDs, missing span name, or >1000 spans. Check the `detail` message; validate against the mapping table above. |
| Agent shows `inactive` right after registering | Correct: status derives from telemetry recency (`AGENT_ACTIVE_MINUTES`/`AGENT_IDLE_MINUTES`), never registration. Send a real trace. |
| Cost shows "Unavailable" | Model not in `backend/app/pricing.json`, or no token usage reported. Add pricing via `PRICING_JSON`. |
| JS SDK: `fetch failed` warnings | Backend unreachable at trace start — spans buffer in memory; call `client.flush()` once reachable, or check `AGENTOPS_ENDPOINT`. |
| TS sample won't compile | Build the SDK first (`cd sdk-js && npm run build`) — the sample imports its types from `dist`. |
| Duplicate-looking spans in Trace Explorer | Replays are deduplicated by client span ID; check you're not generating new IDs per retry in custom HTTP code. |

See also `README.md` (architecture, API list) and `docs/DEPLOYMENT.md`
(production checklist, Supabase migrations 001–003).

## Plan limits and usage (Phase 4)

Every organization has a plan (Free by default; Pro/Team via Stripe checkout — see `docs/DEPLOYMENT.md`). Limits are enforced on the **backend at ingestion time**, per organization:

- **Metered**: executions, traces, and spans created in the current billing period; reported tokens (prompt+completion — traces that report none contribute 0); ingestion volume (bytes of accepted trace/execution creation payloads); and authenticated API requests per day.
- **At a limit (default `block` policy)**: creating a *new* trace/execution returns `402` with a JSON body like `{"detail": {"code": "usage_limit_exceeded", "metric": "executions", "plan": "free", "limit": ..., "used": ..., "policy": "block", "message": "..."}}`. Nothing already accepted is discarded:
  - exact replays (same `client_trace_id`/`client_execution_id`) still deduplicate normally;
  - spans and completion for already-started traces still succeed;
  - dashboard reads and other API-key project endpoints keep working — only new telemetry creation pauses until the next period or a plan upgrade.
- **`warn` policy** (deployment setting): everything is accepted and overage is reported in the dashboard under **Billing & Usage**.
- SDKs treat 402 like any other ingest response: with default options the agent keeps running and the error is recorded (`lastError` / `on_error`); use the SDK's strict mode if you want ingestion failures to surface as exceptions. Buffered events follow the same retry/buffer rules documented above.

View your live counters any time at **Billing & Usage**, or `GET /api/v1/billing/subscription` with your dashboard token.
