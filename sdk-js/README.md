# agentops-sdk (JavaScript / TypeScript)

Official AgentOps SDK for Node.js (≥ 18) and TypeScript agents. Zero runtime
dependencies. Trace your agent, its LLM calls, and its tool use into AgentOps
with nested spans — telemetry failures never crash your agent.

```bash
npm install agentops-sdk
```

```typescript
import { AgentOps } from "agentops-sdk";

const client = new AgentOps({
  apiKey: process.env.AGENTOPS_API_KEY!,   // from AgentOps > Connect Agent (server-side only)
  endpoint: process.env.AGENTOPS_ENDPOINT, // optional; default http://localhost:8000
  redact: true,                            // optional best-effort secret/PII scrubbing
});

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
```

Manual style is also supported: `client.startTrace({...})`, `trace.span(...)`
handles with `setInput/setOutput/setAttribute/setModelUsage/recordError`,
`trace.recordLLMCall/recordToolCall/recordError`, and `trace.complete(status)`.

Options: `timeoutMs` (5000), `maxRetries` (2, transient failures only),
`retryBackoffMs` (300, exponential), `strict` (false — throw telemetry errors),
`onError(err)`, and injectable `fetchFn` for tests. While the backend is
unreachable, work buffers in memory; `await client.flush()` retries delivery.
Inspect `client.lastError` and `client.droppedEvents` for diagnostics.

Redaction is best-effort pattern matching (emails, cards, keys, JWTs,
`key=value` secrets) and is incomplete by nature — don't send data you must
not store. Full guide: the AgentOps repo's `docs/INTEGRATIONS.md`.
