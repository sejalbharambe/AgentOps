"""SDK hardening tests (fake transports; no network needed)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sdk"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from agentops_sdk import AgentOps
from agentops_sdk.client import TelemetryHTTPError


class OkTransport:
    def __init__(self): self.calls = []
    def __call__(self, method, path, payload):
        self.calls.append((method, path, payload))
        if path.endswith("/ingest/traces"):
            return {"trace_id": "trace-1", "execution_id": "exec-1", "agent_id": "agent-1"}
        if path.endswith("/ingest/executions"):
            return {"execution_id": "exec-1", "agent_id": "agent-1"}
        if "/spans" in path:
            return {"id": "span-1", **payload}
        if path.endswith("/complete"):
            return {"trace": {"id": "trace-1", "status": payload.get("status")},
                    "execution": {"id": "exec-1", "status": payload.get("status")}}
        return {"ok": True}


class FlakyTransport:
    """Fails the first N calls with ConnectionError, then delegates to Ok."""
    def __init__(self, failures): self.failures = failures; self.attempts = 0; self.ok = OkTransport()
    def __call__(self, method, path, payload):
        self.attempts += 1
        if self.attempts <= self.failures:
            raise ConnectionError("network down")
        return self.ok(method, path, payload)


def test_successful_trace_sends_idempotency_ids():
    t = OkTransport()
    sdk = AgentOps(api_key="ao_live_test", endpoint="http://t", transport=t, retry_backoff=0.01)
    with sdk.trace(agent_name="A", input="hi") as ex:
        ex.set_output("done")
    assert ex.execution_id == "exec-1" and ex.trace_id == "trace-1" and ex.dropped_events == 0
    create_payload = t.calls[0][2]
    assert create_payload["client_trace_id"]
    span_payloads = [c[2] for c in t.calls if "/spans" in c[1]]
    # legacy record_* calls become spans in trace mode (backend mirrors them to timeline events)
    assert not span_payloads or all(p["client_span_id"] for p in span_payloads)


def test_network_failure_never_crashes_and_reports():
    errors = []
    t = FlakyTransport(failures=10_000)
    sdk = AgentOps(api_key="ao_live_test", endpoint="http://t", transport=t,
                   max_retries=2, retry_backoff=0.01, on_error=errors.append)
    with sdk.trace(agent_name="A", input="hi") as ex:  # must not raise
        ex.set_output("done")
    assert ex.execution_id is None
    assert ex.dropped_events >= 1  # diagnostic, not silent loss
    assert sdk.last_error is not None and errors
    # create attempted 1 + 2 retries (+ fallback complete attempts)
    assert t.attempts >= 3


def test_retry_then_success():
    t = FlakyTransport(failures=2)  # fails twice, third attempt (last retry) succeeds
    sdk = AgentOps(api_key="ao_live_test", endpoint="http://t", transport=t, max_retries=2, retry_backoff=0.01)
    with sdk.trace(agent_name="A", input="hi") as ex:
        ex.set_output("done")
    assert ex.execution_id == "exec-1"
    # create: 2 failures + 1 success = 3 attempts; then complete = 1 more
    assert t.attempts == 4


def test_http_4xx_not_retried_and_strict_raises():
    attempts = {"n": 0}
    def transport(method, path, payload):
        attempts["n"] += 1
        raise TelemetryHTTPError(401, "bad key")
    sdk = AgentOps(api_key="ao_live_test", endpoint="http://t", transport=transport, max_retries=3, retry_backoff=0.01)
    with sdk.trace(agent_name="A", input="hi") as ex:
        ex.set_output("done")
    # create(1, no retry on 401) + fallback complete(1, no retry)
    assert attempts["n"] == 2
    strict_sdk = AgentOps(api_key="ao_live_test", endpoint="http://t", transport=transport, strict=True, retry_backoff=0.01)
    with pytest.raises(TelemetryHTTPError):
        with strict_sdk.trace(agent_name="A", input="hi"):
            pass


def test_failed_trace_records_error():
    t = OkTransport()
    sdk = AgentOps(api_key="ao_live_test", endpoint="http://t", transport=t, retry_backoff=0.01)
    with pytest.raises(RuntimeError):
        with sdk.trace(agent_name="A", input="hi") as ex:
            raise RuntimeError("boom")
    complete = [c for c in t.calls if c[1].endswith("/complete")][0][2]
    assert complete["status"] == "failed" and "boom" in complete["error"]


def test_redaction_scrubs_secrets():
    t = OkTransport()
    sdk = AgentOps(api_key="ao_live_test", endpoint="http://t", transport=t, redact=True, retry_backoff=0.01)
    secret_jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signaturepart"
    with sdk.trace(agent_name="A", input=f"mail me at a@b.com key sk-abcdefghijklmnopqrst {secret_jwt}") as ex:
        ex.set_output("token=supersecretvalue")
    sent = str(t.calls)
    assert "a@b.com" not in sent and "sk-abcdefghijklmnopqrst" not in sent and secret_jwt not in sent
    assert "supersecretvalue" not in sent
    assert "[redacted" in sent


def test_buffered_events_sent_in_fallback_payload():
    state = {"down": True}
    seen = []
    def transport(method, path, payload):
        if state["down"]:
            raise ConnectionError("down")
        seen.append(payload)
        if path.endswith("/ingest/traces"):
            return {"trace_id": "trace-9", "execution_id": "exec-9"}
        if path.endswith("/ingest/executions"):
            return {"execution_id": "exec-9"}
        return {"ok": True}
    sdk = AgentOps(api_key="ao_live_test", endpoint="http://t", transport=transport, max_retries=0, retry_backoff=0.01)
    with sdk.trace(agent_name="A", input="hi") as ex:
        ex.record_tool_call("tool1", input={"x": 1}, output={"y": 2})
        ex.set_output("done")
        state["down"] = False  # backend recovers before trace exit
    assert ex.execution_id == "exec-9"
    fallback = seen[-1]
    assert fallback.get("spans") and any(s["span_type"] == "tool" for s in fallback["spans"])


def test_nested_spans_parent_child_and_failure():
    t = OkTransport()
    sdk = AgentOps(api_key="ao_live_test", endpoint="http://t", transport=t, retry_backoff=0.01)
    with sdk.trace("Research Task") as trace:  # positional trace name (Phase 2 interface)
        with trace.span("Search Web", span_type="tool") as outer:
            with trace.span("HTTP GET", span_type="http") as inner:
                inner.set_output("200 OK")
            outer.set_output({"results": 3})
        with trace.span("Generate Summary", span_type="llm") as llm:
            llm.set_model_usage(model="gpt-4o-mini", prompt_tokens=100, completion_tokens=50)
            llm.set_output("summary")
        trace.set_output("summary")
    span_calls = [c[2] for c in t.calls if "/spans" in c[1]]
    by_name = {p["name"]: p for p in span_calls}
    assert by_name["HTTP GET"]["parent_client_span_id"] == by_name["Search Web"]["client_span_id"]
    assert by_name["Search Web"]["parent_client_span_id"] is None
    assert by_name["Generate Summary"]["prompt_tokens"] == 100
    assert all(p["duration_ms"] is not None for p in span_calls)


def test_span_failure_marks_span_and_trace_failed():
    t = OkTransport()
    sdk = AgentOps(api_key="ao_live_test", endpoint="http://t", transport=t, retry_backoff=0.01)
    with pytest.raises(ValueError):
        with sdk.trace(agent_name="A", input="hi") as trace:
            with trace.span("Risky Op", span_type="tool"):
                raise ValueError("kaput")
    span_calls = [c[2] for c in t.calls if "/spans" in c[1]]
    assert span_calls[0]["status"] == "failed" and "kaput" in span_calls[0]["error_message"]
    complete = [c for c in t.calls if c[1].endswith("/complete")][0][2]
    assert complete["status"] == "failed"
