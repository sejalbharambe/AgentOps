import { test } from "node:test";
import assert from "node:assert/strict";
import { AgentOps } from "../dist/index.js";

function fakeFetch(handler) {
  const calls = [];
  const fn = async (url, init) => {
    calls.push({ url, method: init.method, headers: init.headers, body: JSON.parse(init.body) });
    const out = await handler(url, init, calls.length);
    return { status: out.status ?? 200, json: async () => out.body ?? {} };
  };
  fn.calls = calls;
  return fn;
}

function okHandler(url) {
  if (url.endsWith("/ingest/traces")) return { status: 201, body: { trace_id: "trace-1", execution_id: "exec-1" } };
  if (url.includes("/spans")) return { status: 201, body: { id: "span-x" } };
  if (url.endsWith("/complete")) return { status: 200, body: { execution: { id: "exec-1", status: "success" } } };
  return { status: 200, body: {} };
}

test("constructor requires an apiKey", () => {
  assert.throws(() => new AgentOps({}), /apiKey is required/);
  assert.throws(() => new AgentOps({ apiKey: "" }), /apiKey is required/);
});

test("callback trace creates trace, nested spans parent correctly, completes success", async () => {
  const fetchFn = fakeFetch(okHandler);
  const client = new AgentOps({ apiKey: "ao_live_test", endpoint: "http://t", fetchFn, retryBackoffMs: 1 });
  await client.trace("Research Task", async (trace) => {
    await trace.span("Search Web", { spanType: "tool" }, async (outer) => {
      await outer.span("HTTP GET", { spanType: "http" }, async (inner) => {
        inner.setOutput("200 OK");
      });
      outer.setOutput({ results: 3 });
    });
    await trace.span("Generate Summary", async (llm) => {
      llm.setModelUsage({ model: "gpt-4o-mini", promptTokens: 120, completionTokens: 40 });
      llm.setOutput("summary");
    });
    trace.setOutput("summary");
  });
  const create = fetchFn.calls.find((c) => c.url.endsWith("/ingest/traces"));
  assert.equal(create.body.name, "Research Task");
  assert.equal(create.headers["X-API-Key"], "ao_live_test");
  const spans = fetchFn.calls.filter((c) => c.url.includes("/spans")).map((c) => c.body);
  const byName = Object.fromEntries(spans.map((s) => [s.name, s]));
  assert.equal(byName["HTTP GET"].parent_client_span_id, byName["Search Web"].client_span_id);
  assert.equal(byName["Search Web"].parent_client_span_id, undefined);
  assert.equal(byName["Generate Summary"].prompt_tokens, 120);
  assert.equal(byName["Generate Summary"].metadata.model, "gpt-4o-mini");
  assert.ok(spans.every((s) => typeof s.duration_ms === "number" && s.duration_ms >= 0));
  const complete = fetchFn.calls.find((c) => c.url.endsWith("/complete"));
  assert.equal(complete.body.status, "success");
  assert.equal(complete.body.output, "summary");
});

test("host error is recorded on span + trace and re-thrown", async () => {
  const fetchFn = fakeFetch(okHandler);
  const client = new AgentOps({ apiKey: "ao_live_test", endpoint: "http://t", fetchFn, retryBackoffMs: 1 });
  await assert.rejects(
    client.trace("Boom", async (trace) => {
      await trace.span("Risky Op", { spanType: "tool" }, async () => {
        throw new Error("kaput");
      });
    }),
    /kaput/
  );
  const spans = fetchFn.calls.filter((c) => c.url.includes("/spans")).map((c) => c.body);
  assert.equal(spans[0].status, "failed");
  assert.match(spans[0].error_message, /kaput/);
  const complete = fetchFn.calls.find((c) => c.url.endsWith("/complete"));
  assert.equal(complete.body.status, "failed");
});

test("manual style: startTrace, legacy recorders, complete", async () => {
  const fetchFn = fakeFetch(okHandler);
  const client = new AgentOps({ apiKey: "ao_live_test", endpoint: "http://t", fetchFn, retryBackoffMs: 1 });
  const trace = await client.startTrace({ agentName: "Support Agent", input: "hi" });
  assert.equal(trace.id, "trace-1");
  trace.recordToolCall("track_order", { input: { order_id: "A-1" }, output: { eta: "tomorrow" }, durationMs: 42 });
  trace.recordLLMCall({ model: "gpt-4o-mini", promptTokens: 10, completionTokens: 5, output: "ok" });
  trace.recordError("oops");
  trace.setOutput("done");
  await trace.complete("success");
  await new Promise((r) => setTimeout(r, 20)); // allow fire-and-forget span posts
  const spans = fetchFn.calls.filter((c) => c.url.includes("/spans")).map((c) => c.body);
  assert.ok(spans.some((s) => s.span_type === "tool" && s.duration_ms === 42));
  assert.ok(spans.some((s) => s.span_type === "llm" && s.prompt_tokens === 10));
  assert.ok(spans.some((s) => s.span_type === "error" && s.status === "failed"));
});

test("retries transient 500s then succeeds", async () => {
  let attempts = 0;
  const fetchFn = fakeFetch((url) => {
    if (url.endsWith("/ingest/traces")) {
      attempts++;
      if (attempts < 3) return { status: 500, body: { detail: "boom" } };
    }
    return okHandler(url);
  });
  const client = new AgentOps({ apiKey: "ao_live_test", endpoint: "http://t", fetchFn, retryBackoffMs: 1, maxRetries: 2 });
  const trace = await client.startTrace({ name: "Retry Task" });
  assert.equal(trace.id, "trace-1");
  assert.equal(attempts, 3);
});

test("telemetry failure never crashes host code (non-strict) and flush() recovers", async () => {
  let online = false;
  const fetchFn = fakeFetch((url) => {
    if (!online) throw new Error("ECONNREFUSED");
    return okHandler(url);
  });
  const errors = [];
  const client = new AgentOps({
    apiKey: "ao_live_test", endpoint: "http://t", fetchFn, retryBackoffMs: 1, maxRetries: 0,
    onError: (e) => errors.push(e.message),
  });
  // Host code runs fine even though every telemetry call fails.
  const answer = await client.trace("Offline Task", async (trace) => {
    await trace.span("Op", async (span) => span.setOutput("x"));
    return "agent-answer";
  });
  assert.equal(answer, "agent-answer");
  assert.ok(client.lastError instanceof Error);
  // Backend comes back: flush() delivers the buffered trace.
  online = true;
  await client.flush();
  const creates = fetchFn.calls.filter((c) => c.url.endsWith("/ingest/traces"));
  assert.ok(creates.length >= 2, "creation retried on flush");
});

test("strict mode surfaces telemetry errors", async () => {
  const fetchFn = fakeFetch(() => { throw new Error("down"); });
  const client = new AgentOps({ apiKey: "ao_live_test", endpoint: "http://t", fetchFn, retryBackoffMs: 1, maxRetries: 0, strict: true });
  await assert.rejects(
    client.trace("Strict Task", async () => "ok").catch((e) => {
      // trace() re-throws host errors; telemetry errors surface from startTrace inside.
      throw e;
    }),
    /down|ECONN|fetch/
  );
});

test("redaction scrubs secrets from inputs/outputs/attributes", async () => {
  const fetchFn = fakeFetch(okHandler);
  const client = new AgentOps({ apiKey: "ao_live_test", endpoint: "http://t", fetchFn, retryBackoffMs: 1, redact: true });
  await client.trace("Redact Task", async (trace) => {
    await trace.span("Op", async (span) => {
      span.setOutput("mail me at bob@example.com with key ao_live_secret123 and password=hunter2");
      span.setAttribute("note", "token sk-abcdefghijklmnop123456");
    });
  });
  const span = fetchFn.calls.find((c) => c.url.includes("/spans")).body;
  assert.ok(!String(span.output).includes("bob@example.com"));
  assert.ok(!String(span.output).includes("ao_live_secret123"));
  assert.ok(!String(span.output).includes("hunter2"));
  assert.ok(!String(span.metadata.note).includes("sk-abcdef"));
  assert.match(String(span.output), /redacted/);
});

test("timeout aborts slow requests and retries", async () => {
  let attempts = 0;
  const fetchFn = fakeFetch(async (url, init) => {
    attempts++;
    await new Promise((r) => setTimeout(r, 200));
    if (init.signal?.aborted) throw new Error("AbortError");
    return okHandler(url);
  });
  const client = new AgentOps({ apiKey: "ao_live_test", endpoint: "http://t", fetchFn, retryBackoffMs: 1, maxRetries: 1, timeoutMs: 30 });
  await client.trace("Slow Task", async (trace) => {
    await trace.span("Op", async (s) => s.setOutput("x"));
  });
  assert.ok(attempts >= 2, "retried after timeout");
  assert.ok(client.lastError instanceof Error);
});
