"""AgentOps SDK client (stdlib-only HTTP via urllib).

Two usage styles, both supported:

1. Classic execution tracing (unchanged from v0.1)::

       with client.trace(agent_name="Support Agent", input="Where is my order?") as ex:
           result = run_my_agent(...)
           ex.record_llm_call(model="gpt-4o-mini", prompt_tokens=42, completion_tokens=18)
           ex.set_output(result)

2. Structured traces with nested spans (Phase 2)::

       with client.trace("Research Task") as trace:
           with trace.span("Search Web", span_type="tool") as s:
               results = search_web("AI companies")
               s.set_output(results)
           with trace.span("Generate Summary", span_type="llm") as s:
               s.set_model_usage(model="gpt-4o-mini", prompt_tokens=100, completion_tokens=50)
               result = generate_summary(results)
           trace.set_output(result)

Hardening: per-request timeouts, bounded retries with backoff for transient
failures, client idempotency IDs (retries never duplicate), thread-safe
sends, buffered one-shot fallback when the backend is unreachable at trace
start, and ``last_error``/``on_error`` diagnostics. Telemetry failures never
crash your agent unless strict=True.
"""
from __future__ import annotations

import json
import random
import re
import threading
import time
import traceback
import urllib.request
import urllib.error
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Optional

_REDACT_PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[redacted-email]"),
    (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "[redacted-card]"),
    (re.compile(r"ao_live_[A-Za-z0-9_-]+"), "[redacted-api-key]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[redacted-aws-key]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"), "[redacted-secret]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b"), "[redacted-jwt]"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]+"), "Bearer [redacted]"),
    (re.compile(r"(?i)(api[_-]?key|password|secret|token)\s*[:=]\s*\S+"), r"\1=[redacted]"),
]

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

def _to_text(value: Any, redact: bool) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False)
        except (TypeError, ValueError):
            text = str(value)
    if redact:
        for pat, repl in _REDACT_PATTERNS:
            text = pat.sub(repl, text)
    return text[:20000]


class TelemetryHTTPError(Exception):
    """Raised by the default transport for non-2xx responses (internal)."""
    def __init__(self, status_code: int, message: str = ""):
        super().__init__(message or f"HTTP {status_code}")
        self.status_code = status_code


class _HttpTransport:
    """Injectable transport for testing: callable(method, path, payload) -> dict"""
    def __init__(self, endpoint: str, api_key: str, timeout: float = 10.0):
        self.endpoint = endpoint.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def __call__(self, method: str, path: str, payload: dict) -> dict:
        url = self.endpoint + path
        data = json.dumps(payload).encode()
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Content-Type": "application/json",
            "X-API-Key": self.api_key,
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310 (user-supplied endpoint)
                body = resp.read().decode()
                return json.loads(body) if body else {}
        except urllib.error.HTTPError as e:
            raise TelemetryHTTPError(e.code, f"HTTP {e.code} calling AgentOps") from e


class AgentOps:
    def __init__(
        self,
        api_key: str,
        endpoint: str = "http://localhost:8000",
        *,
        strict: bool = False,
        redact: bool = False,
        timeout: float = 10.0,
        max_retries: int = 2,
        retry_backoff: float = 0.5,
        on_error: Optional[Callable[[Exception], None]] = None,
        transport: Optional[Callable[[str, str, dict], dict]] = None,
    ):
        """
        api_key: ingestion key generated in AgentOps (ao_live_...) — keep it secret, server-side only.
        endpoint: base URL of the AgentOps API, e.g. https://agentops-api.onrender.com
        strict: raise on telemetry errors instead of swallowing them (default False).
        redact: scrub emails / card numbers / common credential patterns from recorded inputs & outputs.
                Best-effort only — it cannot detect every secret; never send data you must not store.
        timeout: per-request HTTP timeout in seconds.
        max_retries: additional attempts for transient failures (0 disables retries).
        retry_backoff: initial backoff seconds; doubles each attempt (with small jitter).
        on_error: optional callback invoked with the exception on telemetry failure.
        """
        if not api_key:
            raise ValueError("AgentOps api_key is required. Create one in the dashboard under Connect Agent.")
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        self.endpoint = endpoint.rstrip("/")
        self.strict = strict
        self.redact = redact
        self.max_retries = max_retries
        self.retry_backoff = retry_backoff
        self.on_error = on_error
        self.last_error: Optional[Exception] = None
        self._transport = transport or _HttpTransport(self.endpoint, api_key, timeout)

    def _report_error(self, exc: Exception):
        self.last_error = exc
        if self.on_error:
            try: self.on_error(exc)
            except Exception: pass  # diagnostics must never break the agent

    def _send(self, method: str, path: str, payload: dict) -> dict:
        attempt = 0
        while True:
            try:
                return self._transport(method, path, payload) or {}
            except TelemetryHTTPError as e:
                retryable = e.status_code == 429 or e.status_code >= 500
                if retryable and attempt < self.max_retries:
                    attempt += 1
                    time.sleep(self.retry_backoff * (2 ** (attempt - 1)) + random.uniform(0, 0.05))
                    continue
                self._report_error(e)
                if self.strict: raise
                return {}
            except Exception as e:  # network errors, custom transport failures: treat as transient
                if attempt < self.max_retries:
                    attempt += 1
                    time.sleep(self.retry_backoff * (2 ** (attempt - 1)) + random.uniform(0, 0.05))
                    continue
                self._report_error(e)
                if self.strict: raise
                return {}

    def trace(self, agent_name: Optional[str] = None, input: Any = None, *, name: Optional[str] = None,
              agent_id: Optional[str] = None, framework: Optional[str] = "custom",
              model: Optional[str] = None, metadata: Optional[dict] = None) -> "ExecutionTrace":
        """Start a trace/execution.

        Backward compatible: ``trace(agent_name="X", input=...)`` and
        ``trace("X")`` (positional name) both work. ``name=`` sets the trace
        display name when it differs from the agent name.
        """
        effective_agent = agent_name or name
        if not effective_agent:
            raise ValueError("trace() requires agent_name (or name).")
        return ExecutionTrace(self, agent_name=effective_agent, input=input, agent_id=agent_id,
                              framework=framework, model=model, metadata=metadata,
                              trace_name=name or effective_agent)

    def start_execution(self, **kw) -> "ExecutionTrace":
        """Non-context-manager alternative: ex = client.start_execution(...); ...; ex.complete(...)"""
        ex = self.trace(**kw)
        ex.__enter__()
        return ex


class SpanContext:
    """One operation inside a trace. Use as a context manager for nesting:

        with trace.span("Search Web", span_type="tool") as span:
            results = search_web(...)
            span.set_output(results)
    """
    def __init__(self, trace: "ExecutionTrace", name: str, span_type: str = "custom",
                 input: Any = None, model: Optional[str] = None, metadata: Optional[dict] = None):
        self._trace = trace
        self.name = name
        self.span_type = span_type
        self.input = _to_text(input, trace._client.redact)
        self.output: Optional[str] = None
        self.model = model
        self.metadata: dict = dict(metadata or {})
        self.error_message: Optional[str] = None
        self.status = "running"
        self.prompt_tokens: Optional[int] = None
        self.completion_tokens: Optional[int] = None
        self.client_span_id = uuid.uuid4().hex
        self.parent_client_span_id: Optional[str] = None  # set when pushed on the stack
        self._started_perf = time.perf_counter()
        self.started_at = _now_iso()
        self.completed_at: Optional[str] = None
        self.duration_ms: Optional[int] = None

    def __enter__(self) -> "SpanContext":
        self._trace._push_span(self)
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:
            self.status = "failed"
            self.error_message = _to_text(f"{exc_type.__name__}: {exc}", self._trace._client.redact)
        elif self.status == "running":
            self.status = "success"
        self._finish()
        return False  # never swallow the agent's own exceptions

    def _finish(self):
        if self.completed_at is not None:
            return
        self.completed_at = _now_iso()
        self.duration_ms = int((time.perf_counter() - self._started_perf) * 1000)
        self._trace._pop_span(self)
        self._trace._finish_span(self)

    # -- recording --------------------------------------------------------
    def set_output(self, output: Any):
        self.output = _to_text(output, self._trace._client.redact)
        return self

    def set_input(self, input: Any):
        self.input = _to_text(input, self._trace._client.redact)
        return self

    def set_attribute(self, key: str, value: Any):
        self.metadata[key] = value
        return self

    def set_attributes(self, attributes: dict):
        self.metadata.update(attributes or {})
        return self

    def set_model_usage(self, model: Optional[str] = None, prompt_tokens: Optional[int] = None,
                        completion_tokens: Optional[int] = None):
        if model: self.model = model
        if prompt_tokens is not None: self.prompt_tokens = prompt_tokens
        if completion_tokens is not None: self.completion_tokens = completion_tokens
        return self

    # alias with a shorter name
    set_usage = set_model_usage

    def record_error(self, error: Any):
        self.status = "failed"
        self.error_message = _to_text(error, self._trace._client.redact)
        return self

    def to_payload(self) -> dict:
        return {
            "client_span_id": self.client_span_id,
            "parent_client_span_id": self.parent_client_span_id,
            "span_type": self.span_type,
            "name": self.name,
            "status": self.status,
            "input": self.input,
            "output": self.output,
            "model": self.model,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "error_message": self.error_message,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "duration_ms": self.duration_ms,
            "metadata": self.metadata or None,
        }


class ExecutionTrace:
    """A trace (one execution) containing zero or more spans."""
    def __init__(self, client: AgentOps, agent_name: str, input: Any = None, agent_id=None,
                 framework="custom", model=None, metadata=None, trace_name: Optional[str] = None):
        self._client = client
        self.agent_name = agent_name
        self.name = trace_name or agent_name
        self.agent_id = agent_id
        self.framework = framework
        self.model = model
        self.metadata = metadata
        self._input = _to_text(input, client.redact)
        self.output: Optional[str] = None
        self.execution_id: Optional[str] = None
        self.trace_id: Optional[str] = None
        self.client_execution_id = uuid.uuid4().hex  # idempotency key (also sent as client_trace_id)
        self.dropped_events = 0
        self._started = time.perf_counter()
        self._started_at = _now_iso()
        self._prompt_tokens: Optional[int] = None
        self._completion_tokens: Optional[int] = None
        self._pending_spans: list[dict] = []
        self._pending_events: list[dict] = []
        self._span_stack: list[SpanContext] = []
        self._lock = threading.Lock()

    # -- context manager --------------------------------------------------
    def __enter__(self) -> "ExecutionTrace":
        payload = {
            "agent_id": self.agent_id, "agent_name": self.agent_name, "framework": self.framework,
            "name": self.name, "status": "running", "input": self._input, "model": self.model,
            "metadata": self.metadata, "started_at": self._started_at,
            "client_trace_id": self.client_execution_id,
        }
        resp = self._client._send("POST", "/api/v1/ingest/traces", payload)
        with self._lock:
            self.trace_id = resp.get("trace_id")
            self.execution_id = resp.get("execution_id")
            self.agent_id = resp.get("agent_id") or self.agent_id
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:
            msg = f"{exc_type.__name__}: {exc}"
            self._finish_open_spans(error=msg)
            self.fail(error=msg, _tb=traceback.format_tb(tb))
        else:
            self._finish_open_spans(error=None)
            self.complete()
        return False  # never swallow the agent's own exceptions

    # -- spans --------------------------------------------------------------
    def span(self, name: str, span_type: str = "custom", input: Any = None,
             model: Optional[str] = None, metadata: Optional[dict] = None) -> SpanContext:
        return SpanContext(self, name, span_type=span_type, input=input, model=model, metadata=metadata)

    def _push_span(self, span: SpanContext):
        with self._lock:
            span.parent_client_span_id = self._span_stack[-1].client_span_id if self._span_stack else None
            self._span_stack.append(span)

    def _pop_span(self, span: SpanContext):
        with self._lock:
            if span in self._span_stack:
                self._span_stack.remove(span)

    def _finish_open_spans(self, error: Optional[str]):
        with self._lock:
            open_spans = list(reversed(self._span_stack))
        for span in open_spans:
            if error:
                span.status = "failed"
                span.error_message = _to_text(error, self._client.redact)
            elif span.status == "running":
                span.status = "success"
            span._finish()

    def _finish_span(self, span: SpanContext):
        payload = span.to_payload()
        with self._lock:
            trace_id = self.trace_id
        if trace_id:
            resp = self._client._send("POST", f"/api/v1/ingest/traces/{trace_id}/spans", payload)
            if not resp:
                with self._lock: self._pending_spans.append(payload)
        else:
            with self._lock: self._pending_spans.append(payload)

    def _record_span(self, span_type: str, name: str, input=None, output=None, model=None,
                     prompt_tokens=None, completion_tokens=None, duration_ms=None,
                     status: str = "success", error_message=None, metadata=None):
        """Immediately-recorded span backing the legacy record_* methods."""
        span = SpanContext(self, name, span_type=span_type, input=input, model=model, metadata=metadata)
        span.output = _to_text(output, self._client.redact)
        span.prompt_tokens = prompt_tokens
        span.completion_tokens = completion_tokens
        span.status = status
        span.error_message = _to_text(error_message, self._client.redact) if error_message else None
        if duration_ms is not None:
            # pretend it started duration_ms ago so timestamps/duration line up
            span._started_perf = time.perf_counter() - (duration_ms / 1000.0)
        with self._lock:
            span.parent_client_span_id = self._span_stack[-1].client_span_id if self._span_stack else None
        span._finish()
        return span

    # -- legacy-compatible recording ---------------------------------------
    def set_output(self, output: Any):
        self.output = _to_text(output, self._client.redact)
        return self

    def set_model(self, model: str, prompt_tokens: Optional[int] = None, completion_tokens: Optional[int] = None):
        self.model = model
        if prompt_tokens is not None: self._prompt_tokens = prompt_tokens
        if completion_tokens is not None: self._completion_tokens = completion_tokens
        return self

    def record_llm_call(self, name: Optional[str] = None, input: Any = None, output: Any = None,
                        model: Optional[str] = None, prompt_tokens: Optional[int] = None,
                        completion_tokens: Optional[int] = None, duration_ms: Optional[int] = None,
                        status: str = "success"):
        if model: self.model = model
        if prompt_tokens is not None: self._prompt_tokens = (self._prompt_tokens or 0) + prompt_tokens
        if completion_tokens is not None: self._completion_tokens = (self._completion_tokens or 0) + completion_tokens
        meta = {"model": model} if model else None
        return self._record_span("llm", name or (f"LLM call — {model}" if model else "LLM call"),
                                 input=input, output=output, model=model,
                                 prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
                                 duration_ms=duration_ms, status=status, metadata=meta)

    def record_tool_call(self, name: str, input: Any = None, output: Any = None,
                         duration_ms: Optional[int] = None, status: str = "success"):
        return self._record_span("tool", f"Tool call — {name}", input=input, output=output,
                                 duration_ms=duration_ms, status=status)

    def record_event(self, event_type: str, name: Optional[str] = None, **kw):
        payload = {
            "event_type": event_type, "name": name,
            "input": _to_text(kw.get("input"), self._client.redact),
            "output": _to_text(kw.get("output"), self._client.redact),
            "duration_ms": kw.get("duration_ms"), "status": kw.get("status"),
            "metadata": kw.get("metadata"), "timestamp": _now_iso(),
            "client_event_id": uuid.uuid4().hex,
        }
        with self._lock:
            ex_id = self.execution_id
            if ex_id:
                self._client._send("POST", f"/api/v1/ingest/executions/{ex_id}/events", payload)
            else:
                self._pending_events.append(payload)
        return payload

    def record_error(self, error: Any):
        msg = _to_text(error, self._client.redact)
        return self._record_span("error", "Error", output=msg, status="failed", error_message=msg)

    def flush(self) -> int:
        """Best-effort delivery of buffered spans/events. Returns count still pending."""
        with self._lock:
            trace_id, ex_id = self.trace_id, self.execution_id
            spans, self._pending_spans = self._pending_spans, []
            events, self._pending_events = self._pending_events, []
        remaining = 0
        if trace_id:
            for payload in spans:
                if not self._client._send("POST", f"/api/v1/ingest/traces/{trace_id}/spans", payload):
                    remaining += 1
                    with self._lock: self._pending_spans.append(payload)
        else:
            remaining += len(spans)
            with self._lock: self._pending_spans = spans + self._pending_spans
        if ex_id:
            for payload in events:
                if not self._client._send("POST", f"/api/v1/ingest/executions/{ex_id}/events", payload):
                    remaining += 1
                    with self._lock: self._pending_events.append(payload)
        else:
            remaining += len(events)
            with self._lock: self._pending_events = events + self._pending_events
        return remaining

    # -- completion -------------------------------------------------------
    def _duration_ms(self) -> int:
        return int((time.perf_counter() - self._started) * 1000)

    def _buffered_spans(self) -> list[dict]:
        with self._lock:
            spans = list(self._pending_spans)
            for ev in self._pending_events:
                spans.append({
                    "client_span_id": f"evt:{ev['client_event_id']}",
                    "parent_client_span_id": None,
                    "span_type": {"llm_call": "llm", "tool_invocation": "tool", "tool_response": "tool", "error": "error"}.get(ev["event_type"], "custom"),
                    "name": ev.get("name") or ev["event_type"], "status": ev.get("status") or "success",
                    "input": ev.get("input"), "output": ev.get("output"), "model": None,
                    "prompt_tokens": None, "completion_tokens": None,
                    "error_message": ev.get("output") if ev["event_type"] in ("failed", "error") else None,
                    "started_at": ev.get("timestamp"), "completed_at": ev.get("timestamp"),
                    "duration_ms": ev.get("duration_ms"),
                    "metadata": {**(ev.get("metadata") or {}), "event_type": ev["event_type"]},
                })
        return spans

    def _complete_payload(self, status: str, **extra) -> dict:
        payload = {
            "agent_id": self.agent_id, "agent_name": self.agent_name, "framework": self.framework,
            "name": self.name, "status": status, "input": self._input, "model": self.model,
            "prompt_tokens": self._prompt_tokens, "completion_tokens": self._completion_tokens,
            "started_at": self._started_at, "completed_at": _now_iso(), "duration_ms": self._duration_ms(),
            "metadata": self.metadata, "client_trace_id": self.client_execution_id,
            "spans": self._buffered_spans(),
        }
        payload.update(extra)
        return payload

    def _finish(self, status: str, error: Optional[str] = None):
        if self.trace_id:
            payload = {
                "status": status, "output": self.output, "model": self.model,
                "prompt_tokens": self._prompt_tokens, "completion_tokens": self._completion_tokens,
                "duration_ms": self._duration_ms(), "completed_at": _now_iso(),
                "spans": self._buffered_spans(),
            }
            if error is not None: payload["error"] = error
            resp = self._client._send("POST", f"/api/v1/ingest/traces/{self.trace_id}/complete", payload)
            with self._lock:
                self._pending_spans = []
            return resp
        # Backend was unreachable at start: one-shot trace with all buffered spans.
        resp = self._client._send("POST", "/api/v1/ingest/traces",
                                  self._complete_payload(status, output=self.output, error=error))
        self.trace_id = resp.get("trace_id")
        self.execution_id = resp.get("execution_id")
        if not self.trace_id:
            self.dropped_events += len(self._buffered_spans()) + 1
        else:
            with self._lock:
                self._pending_spans = []; self._pending_events = []
        return resp

    def complete(self, output: Any = None):
        if output is not None:
            self.set_output(output)
        return self._finish("success")

    def fail(self, error: Any = None, _tb=None):
        msg = _to_text(error, self._client.redact) or "Execution failed"
        if _tb:
            msg = msg + "\n" + "".join(_tb)
        return self._finish("failed", error=msg)
