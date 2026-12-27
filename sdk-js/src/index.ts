/**
 * AgentOps JavaScript/TypeScript SDK (zero runtime dependencies, Node >= 18).
 *
 * Callback style:
 *
 *   const client = new AgentOps({ apiKey: process.env.AGENTOPS_API_KEY! });
 *   await client.trace("Research Task", async (trace) => {
 *     await trace.span("Search Web", async (span) => {
 *       span.setAttribute("query", "AI research");
 *     });
 *   });
 *
 * Manual style:
 *
 *   const trace = await client.startTrace({ name: "Research Task", agentId });
 *   const span = trace.span("Search Web", { spanType: "tool" });
 *   span.setOutput(result);
 *   await trace.complete("success");
 *
 * Telemetry failures never crash your agent unless `strict: true`.
 * Host exceptions inside a callback are recorded on the span/trace, then
 * re-thrown to your code unchanged.
 */
import { redactText, redactValue, toText } from "./redact.js";

export type SpanType = "llm" | "tool" | "http" | "custom" | "error" | (string & {});
export type SpanStatus = "running" | "success" | "failed";
export type FetchFn = (url: string, init: { method: string; headers: Record<string, string>; body: string; signal?: AbortSignal }) => Promise<{ status: number; json: () => Promise<unknown> }>;

export interface AgentOpsOptions {
  apiKey: string;
  /** Base URL of your AgentOps API, e.g. "https://api.example.com". No trailing path needed. */
  endpoint?: string;
  /** Scrub emails/secrets/etc. from recorded inputs/outputs (best-effort). Default false. */
  redact?: boolean;
  /** Per-request timeout in ms. Default 5000. */
  timeoutMs?: number;
  /** Retries for transient failures (network/429/5xx). Default 2 (3 attempts). */
  maxRetries?: number;
  /** Base backoff between retries in ms (exponential). Default 300. */
  retryBackoffMs?: number;
  /** Throw telemetry errors to the caller instead of swallowing them. Default false. */
  strict?: boolean;
  /** Called with telemetry errors (never with host/agent errors). */
  onError?: (error: Error) => void;
  /** Inject a custom fetch implementation (used by tests). */
  fetchFn?: FetchFn;
}

export interface TraceOptions {
  name?: string;
  agentId?: string;
  agentName?: string;
  framework?: string;
  input?: unknown;
  metadata?: Record<string, unknown>;
}

export interface SpanOptions {
  spanType?: SpanType;
  input?: unknown;
  attributes?: Record<string, unknown>;
}

export interface ModelUsage {
  model?: string;
  promptTokens?: number;
  completionTokens?: number;
  estimatedCost?: number;
}

interface QueuedOp {
  kind: "create" | "span" | "complete";
  path: string;
  payload: Record<string, unknown>;
}

function nowIso(): string {
  return new Date().toISOString();
}

function errText(err: unknown): string {
  if (err instanceof Error) return err.message;
  return String(err);
}

export class AgentOps {
  readonly endpoint: string;
  lastError: Error | null = null;
  droppedEvents = 0;

  private readonly apiKey: string;
  private readonly redact: boolean;
  private readonly timeoutMs: number;
  private readonly maxRetries: number;
  private readonly retryBackoffMs: number;
  private readonly strict: boolean;
  private readonly onError?: (error: Error) => void;
  private readonly fetchFn: FetchFn;
  private queue: QueuedOp[] = [];
  private draining: Promise<void> | null = null;

  constructor(options: AgentOpsOptions) {
    if (!options || !options.apiKey || typeof options.apiKey !== "string") {
      throw new Error("AgentOps: apiKey is required (create one in AgentOps > Connect Agent).");
    }
    this.apiKey = options.apiKey;
    this.endpoint = (options.endpoint || "http://localhost:8000").replace(/\/+$/, "");
    this.redact = options.redact ?? false;
    this.timeoutMs = options.timeoutMs ?? 5000;
    this.maxRetries = options.maxRetries ?? 2;
    this.retryBackoffMs = options.retryBackoffMs ?? 300;
    this.strict = options.strict ?? false;
    this.onError = options.onError;
    this.fetchFn =
      options.fetchFn ??
      (async (url, init) => {
        const res = await fetch(url, init);
        return {
          status: res.status,
          json: async () => {
            const text = await res.text();
            try {
              return text ? JSON.parse(text) : {};
            } catch {
              return {};
            }
          },
        };
      });
  }

  /**
   * Callback style: creates a trace, runs `fn`, completes it success/failed.
   * Host errors are recorded and re-thrown.
   */
  async trace<T>(name: string, fn: (trace: TraceHandle) => Promise<T>): Promise<T>;
  async trace<T>(options: TraceOptions, fn: (trace: TraceHandle) => Promise<T>): Promise<T>;
  async trace<T>(nameOrOptions: string | TraceOptions, fn: (trace: TraceHandle) => Promise<T>): Promise<T> {
    const trace = await this.startTrace(typeof nameOrOptions === "string" ? { name: nameOrOptions } : nameOrOptions);
    let status: "success" | "failed" = "success";
    let error: string | undefined;
    try {
      const result = await fn(trace);
      return result;
    } catch (err) {
      status = "failed";
      error = errText(err);
      throw err;
    } finally {
      await trace.complete(status, error ? { error } : undefined).catch(() => undefined);
    }
  }

  /** Manual style: create a trace and drive spans/completion yourself. */
  async startTrace(options: TraceOptions | string = {}): Promise<TraceHandle> {
    const opts: TraceOptions = typeof options === "string" ? { name: options } : options;
    const trace = new TraceHandle(this, opts);
    this.traces.add(trace);
    await trace.ensureCreated();
    return trace;
  }

  /** Send anything still buffered. Safe to call anytime; never throws unless strict. */
  async flush(): Promise<void> {
    for (const trace of [...this.traces]) {
      await trace.ensureCreated().catch(() => undefined);
      await trace.sendPendingComplete().catch(() => undefined);
    }
    await this.drainQueue();
  }

  private readonly traces = new Set<TraceHandle>();

  /** @internal */
  _forgetTrace(trace: TraceHandle): void {
    this.traces.delete(trace);
  }

  // ---- internal transport ----

  /** @internal */
  _prepare(value: unknown): unknown {
    if (!this.redact) return value;
    if (typeof value === "string") return redactText(value);
    return redactValue(value);
  }

  /** @internal */
  _toText(value: unknown): string | undefined {
    return toText(this._prepare(value));
  }

  /** @internal */
  _enqueue(op: QueuedOp): void {
    this.queue.push(op);
    // Fire-and-forget drain; completion paths await flush explicitly.
    void this.drainQueue().catch(() => undefined);
  }

  /** @internal */
  async _post(path: string, payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    const url = `${this.endpoint}${path}`;
    let lastErr: Error | null = null;
    for (let attempt = 0; attempt <= this.maxRetries; attempt++) {
      if (attempt > 0) {
        const backoff = this.retryBackoffMs * 2 ** (attempt - 1) + Math.floor(Math.random() * 50);
        await new Promise((r) => setTimeout(r, backoff));
      }
      const controller = typeof AbortController !== "undefined" ? new AbortController() : undefined;
      const timer = controller ? setTimeout(() => controller.abort(), this.timeoutMs) : undefined;
      try {
        const res = await this.fetchFn(url, {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-API-Key": this.apiKey },
          body: JSON.stringify(payload),
          signal: controller?.signal,
        });
        if (timer) clearTimeout(timer);
        if (res.status === 429 || res.status >= 500) {
          lastErr = new Error(`AgentOps: POST ${path} failed with status ${res.status}`);
          continue; // transient: retry
        }
        if (res.status >= 400) {
          let detail = "";
          try {
            const body = (await res.json()) as { detail?: unknown };
            detail = typeof body?.detail === "string" ? `: ${body.detail}` : "";
          } catch { /* ignore */ }
          throw new Error(`AgentOps: POST ${path} failed with status ${res.status}${detail}`);
        }
        return (await res.json()) as Record<string, unknown>;
      } catch (err) {
        if (timer) clearTimeout(timer);
        if (err instanceof Error && err.message.startsWith("AgentOps: POST")) throw err; // non-retryable 4xx
        lastErr = err instanceof Error ? err : new Error(String(err));
        // network error / timeout: retry
      }
    }
    throw lastErr ?? new Error(`AgentOps: POST ${path} failed`);
  }

  private async drainQueue(): Promise<void> {
    if (this.draining) return this.draining;
    this.draining = (async () => {
      while (this.queue.length > 0) {
        const op = this.queue[0];
        try {
          await this._post(op.path, op.payload);
          this.queue.shift();
        } catch (err) {
          this.lastError = err instanceof Error ? err : new Error(String(err));
          try { this.onError?.(this.lastError); } catch { /* ignore callback errors */ }
          if (this.strict) throw this.lastError;
          // Leave the op queued for a later flush(); count not-yet-sent ops as buffered, not dropped.
          break;
        }
      }
    })().finally(() => {
      this.draining = null;
    });
    return this.draining;
  }

  /** @internal */
  _noteDropped(count = 1): void {
    this.droppedEvents += count;
  }

  /** @internal */
  get _strict(): boolean {
    return this.strict;
  }

  /** @internal */
  _recordError(error: Error): void {
    this.lastError = error;
    try {
      this.onError?.(error);
    } catch {
      /* ignore callback errors */
    }
  }
}

export class TraceHandle {
  /** Server trace ID (set after creation; undefined while buffered-offline). */
  id: string | undefined;
  /** Server execution ID for this trace. */
  executionId: string | undefined;
  readonly clientTraceId: string;
  readonly name: string;

  private readonly client: AgentOps;
  private readonly opts: TraceOptions;
  private readonly startedAt: string;
  private created = false;
  private completed = false;
  private readonly stack: SpanHandle[] = [];
  private createPromise: Promise<void> | null = null;

  constructor(client: AgentOps, opts: TraceOptions) {
    this.client = client;
    this.opts = opts;
    this.name = opts.name || opts.agentName || "Execution";
    this.clientTraceId =
      typeof crypto !== "undefined" && "randomUUID" in crypto
        ? crypto.randomUUID()
        : `trace-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    this.startedAt = nowIso();
  }

  private pendingSpans: SpanHandle[] = [];

  /** @internal */
  async ensureCreated(): Promise<void> {
    if (this.created) return;
    if (!this.createPromise) {
      this.createPromise = (async () => {
        try {
          const res = await this.client._post("/api/v1/ingest/traces", {
            agent_id: this.opts.agentId,
            agent_name: this.opts.agentName,
            framework: this.opts.framework,
            name: this.name,
            status: "running",
            input: this.client._prepare(this.opts.input),
            client_trace_id: this.clientTraceId,
            started_at: this.startedAt,
            metadata: this.client._prepare(this.opts.metadata),
          });
          this.id = typeof res.trace_id === "string" ? res.trace_id : undefined;
          this.executionId = typeof res.execution_id === "string" ? res.execution_id : undefined;
          this.created = true;
          // Flush spans buffered while offline (backend keys spans by server trace ID).
          const pending = this.pendingSpans.splice(0);
          for (const span of pending) this.sendSpanNow(span);
        } catch (err) {
          // Buffered: spans stay pending; flush()/complete() retry creation.
          this.createPromise = null;
          const error = err instanceof Error ? err : new Error(String(err));
          this.client._recordError(error);
          if (this.client._strict) throw error;
        }
      })();
    }
    return this.createPromise;
  }

  private sendSpanNow(span: SpanHandle): void {
    if (!this.id) {
      this.pendingSpans.push(span);
      return;
    }
    void this.client
      ._post(`/api/v1/ingest/traces/${this.id}/spans`, span.toPayload())
      .catch(() => {
        this.client._noteDropped();
        this.pendingSpans.push(span);
      });
  }

  /**
   * Callback style: `await trace.span("Op", async (span) => { ... })`
   * Manual style:  `const span = trace.span("Op", { spanType: "tool" })`
   * Spans created inside a callback are parented to the enclosing span.
   */
  span<T>(name: string, fn: (span: SpanHandle) => Promise<T>): Promise<T>;
  span<T>(name: string, options: SpanOptions, fn: (span: SpanHandle) => Promise<T>): Promise<T>;
  span(name: string, options?: SpanOptions): SpanHandle;
  span(name: string, optionsOrFn?: SpanOptions | ((span: SpanHandle) => Promise<unknown>), maybeFn?: (span: SpanHandle) => Promise<unknown>): SpanHandle | Promise<unknown> {
    const fn = typeof optionsOrFn === "function" ? optionsOrFn : maybeFn;
    const options: SpanOptions = typeof optionsOrFn === "function" ? {} : (optionsOrFn ?? {});
    const parent = this.stack[this.stack.length - 1];
    const span = new SpanHandle(this, this.client, {
      name,
      spanType: options.spanType ?? "custom",
      input: options.input,
      attributes: options.attributes,
      parentClientSpanId: parent?.clientSpanId,
      startedAt: nowIso(),
    });
    if (!fn) return span;
    return (async () => {
      this.stack.push(span);
      try {
        const result = await fn(span);
        await span.finish("success");
        return result;
      } catch (err) {
        await span.finish("failed", errText(err)).catch(() => undefined);
        throw err;
      } finally {
        this.stack.pop();
      }
    })();
  }

  setOutput(output: unknown): this {
    this.output = output;
    return this;
  }
  private output: unknown;

  /** Legacy-compatible one-shot LLM recording (creates a finished llm span). */
  recordLLMCall(input: { model?: string; promptTokens?: number; completionTokens?: number; input?: unknown; output?: unknown; name?: string; durationMs?: number } = {}): SpanHandle {
    const span = this.span(input.name ?? `LLM call${input.model ? ` — ${input.model}` : ""}`, { spanType: "llm", input: input.input });
    span.setModelUsage({ model: input.model, promptTokens: input.promptTokens, completionTokens: input.completionTokens });
    if (input.output !== undefined) span.setOutput(input.output);
    void span.finish("success", undefined, input.durationMs).catch(() => undefined);
    return span;
  }

  /** Legacy-compatible one-shot tool recording (creates a finished tool span). */
  recordToolCall(name: string, input: { input?: unknown; output?: unknown; durationMs?: number } = {}): SpanHandle {
    const span = this.span(name, { spanType: "tool", input: input.input });
    if (input.output !== undefined) span.setOutput(input.output);
    void span.finish("success", undefined, input.durationMs).catch(() => undefined);
    return span;
  }

  /** Record an error event on this trace (finished error span). */
  recordError(message: string, name = "Error"): SpanHandle {
    const span = this.span(name, { spanType: "error" });
    span.setError(message);
    void span.finish("failed").catch(() => undefined);
    return span;
  }

  async complete(status: "success" | "failed" = "success", opts: { output?: unknown; error?: string; model?: string; promptTokens?: number; completionTokens?: number } = {}): Promise<void> {
    if (this.completed) return;
    this.completed = true;
    await this.ensureCreated();
    if (!this.created) {
      // One more creation attempt through the client's flush (covers callers
      // that never awaited startTrace while the backend was unreachable).
      await this.client.flush().catch(() => undefined);
      await this.ensureCreated();
    }
    const payload: Record<string, unknown> = {
      status,
      output: this.client._prepare(opts.output ?? this.output),
      error: opts.error ? this.client._prepare(opts.error) : undefined,
      model: opts.model,
      prompt_tokens: opts.promptTokens,
      completion_tokens: opts.completionTokens,
    };
    if (this.created && this.id) {
      try {
        const res = await this.client._post(`/api/v1/ingest/traces/${this.id}/complete`, payload);
        const exec = (res.execution ?? {}) as Record<string, unknown>;
        if (typeof exec.id === "string") this.executionId = exec.id;
        this.client._forgetTrace(this);
      } catch {
        this.client._noteDropped();
        this.client._forgetTrace(this);
      }
    } else {
      // Still offline: buffered spans/completion stay pending for a later
      // flush() (the trace remains registered until then).
      this.pendingComplete = payload;
    }
  }

  private pendingComplete: Record<string, unknown> | undefined;

  /** @internal */
  async sendPendingComplete(): Promise<void> {
    if (!this.pendingComplete || !this.created || !this.id) return;
    const payload = this.pendingComplete;
    await this.client._post(`/api/v1/ingest/traces/${this.id}/complete`, payload);
    this.pendingComplete = undefined;
    this.client._forgetTrace(this);
  }

  /** @internal */
  _sendSpan(span: SpanHandle): void {
    if (this.created && this.id) this.sendSpanNow(span);
    else this.pendingSpans.push(span);
  }

  /** @internal */
  get _pendingSpanCount(): number {
    return this.pendingSpans.length;
  }
}

export class SpanHandle {
  readonly clientSpanId: string;
  readonly name: string;
  readonly spanType: SpanType;

  private readonly trace: TraceHandle;
  private readonly client: AgentOps;
  private readonly parentClientSpanId?: string;
  private readonly startedAt: string;
  private input: unknown;
  private output: unknown;
  private model?: string;
  private promptTokens?: number;
  private completionTokens?: number;
  private estimatedCost?: number;
  private errorMessage?: string;
  private status: SpanStatus = "success";
  private readonly attributes: Record<string, unknown> = {};
  private finished = false;

  constructor(trace: TraceHandle, client: AgentOps, init: { name: string; spanType: SpanType; input?: unknown; attributes?: Record<string, unknown>; parentClientSpanId?: string; startedAt: string }) {
    this.trace = trace;
    this.client = client;
    this.name = init.name;
    this.spanType = init.spanType;
    this.input = init.input;
    if (init.attributes) Object.assign(this.attributes, init.attributes);
    this.parentClientSpanId = init.parentClientSpanId;
    this.startedAt = init.startedAt;
    this.clientSpanId =
      typeof crypto !== "undefined" && "randomUUID" in crypto
        ? crypto.randomUUID()
        : `span-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  }

  setInput(input: unknown): this { this.input = input; return this; }
  setOutput(output: unknown): this { this.output = output; return this; }
  setAttribute(key: string, value: unknown): this { this.attributes[key] = value; return this; }
  setAttributes(attrs: Record<string, unknown>): this { Object.assign(this.attributes, attrs); return this; }
  setModelUsage(usage: ModelUsage): this {
    if (usage.model !== undefined) { this.model = usage.model; this.attributes.model = usage.model; }
    if (usage.promptTokens !== undefined) this.promptTokens = usage.promptTokens;
    if (usage.completionTokens !== undefined) this.completionTokens = usage.completionTokens;
    if (usage.estimatedCost !== undefined) this.estimatedCost = usage.estimatedCost;
    return this;
  }
  setError(message: string): this { this.errorMessage = message; this.status = "failed"; return this; }
  recordError(message: string): this { return this.setError(message); }
  setStatus(status: SpanStatus): this { this.status = status; return this; }

  /** Create a child span (callback or manual style), parented to this span. */
  span<T>(name: string, fn: (span: SpanHandle) => Promise<T>): Promise<T>;
  span<T>(name: string, options: SpanOptions, fn: (span: SpanHandle) => Promise<T>): Promise<T>;
  span(name: string, options?: SpanOptions): SpanHandle;
  span(name: string, optionsOrFn?: SpanOptions | ((span: SpanHandle) => Promise<unknown>), maybeFn?: (span: SpanHandle) => Promise<unknown>): SpanHandle | Promise<unknown> {
    const fn = typeof optionsOrFn === "function" ? optionsOrFn : maybeFn;
    const options: SpanOptions = typeof optionsOrFn === "function" ? {} : (optionsOrFn ?? {});
    const child = new SpanHandle(this.trace, this.client, {
      name,
      spanType: options.spanType ?? "custom",
      input: options.input,
      attributes: options.attributes,
      parentClientSpanId: this.clientSpanId,
      startedAt: nowIso(),
    });
    if (!fn) return child;
    return (async () => {
      try {
        const result = await fn(child);
        await child.finish("success");
        return result;
      } catch (err) {
        await child.finish("failed", errText(err)).catch(() => undefined);
        throw err;
      }
    })();
  }

  /** Finish the span and send it. Called automatically in callback style. */
  async finish(status?: SpanStatus, error?: string, durationMs?: number): Promise<void> {
    if (this.finished) return;
    this.finished = true;
    if (status) this.status = status;
    if (error && !this.errorMessage) this.errorMessage = error;
    if (this.errorMessage) this.status = "failed";
    this.durationOverride = durationMs;
    await this.trace.ensureCreated();
    this.trace._sendSpan(this);
  }
  private durationOverride?: number;

  /** @internal */
  toPayload(): Record<string, unknown> {
    const completedAt = nowIso();
    const duration =
      this.durationOverride ??
      Math.max(0, Date.parse(completedAt) - Date.parse(this.startedAt));
    const metadata = Object.keys(this.attributes).length > 0 ? this.client._prepare({ ...this.attributes }) : undefined;
    return {
      client_span_id: this.clientSpanId,
      parent_client_span_id: this.parentClientSpanId,
      span_type: this.spanType,
      name: this.name,
      status: this.status,
      input: this.client._prepare(this.input),
      output: this.client._prepare(this.output),
      model: this.model,
      prompt_tokens: this.promptTokens,
      completion_tokens: this.completionTokens,
      estimated_cost: this.estimatedCost,
      error_message: this.errorMessage ? this.client._prepare(this.errorMessage) : undefined,
      started_at: this.startedAt,
      completed_at: completedAt,
      duration_ms: duration,
      metadata,
    };
  }
}

export default AgentOps;
