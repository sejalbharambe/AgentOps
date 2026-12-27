"""OpenTelemetry-compatible example — sends OTLP/JSON to AgentOps.

This uses plain urllib (stdlib) so it runs anywhere. In a real
OpenTelemetry setup you would point your SDK/collector exporter at
POST /api/v1/ingest/otlp/traces with the X-API-Key header — see
docs/INTEGRATIONS.md for the supported-field mapping and limitations.

Setup:
    export AGENTOPS_API_KEY=ao_live_...
    export AGENTOPS_ENDPOINT=http://localhost:8000
    python examples/otel_example.py
"""
import json, os, secrets, urllib.request
from datetime import datetime, timezone, timedelta

API_KEY = os.environ.get("AGENTOPS_API_KEY")
ENDPOINT = os.environ.get("AGENTOPS_ENDPOINT", "http://localhost:8000").rstrip("/")
if not API_KEY:
    raise SystemExit("AGENTOPS_API_KEY is not set. Create a key in AgentOps > Connect Agent, then export it.")


def nano(dt):
    return str(int(dt.timestamp() * 1_000_000_000))


def attr(key, value):
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    return {"key": key, "value": {"stringValue": str(value)}}


def main():
    t0 = datetime.now(timezone.utc)
    trace_id = secrets.token_hex(16)
    root_id = secrets.token_hex(8)
    child_id = secrets.token_hex(8)
    llm_id = secrets.token_hex(8)

    def span(span_id, parent, name, kind, off_ms, dur_ms, attrs, code=1):
        return {
            "traceId": trace_id, "spanId": span_id, "parentSpanId": parent,
            "name": name, "kind": kind,
            "startTimeUnixNano": nano(t0 + timedelta(milliseconds=off_ms)),
            "endTimeUnixNano": nano(t0 + timedelta(milliseconds=off_ms + dur_ms)),
            "attributes": attrs, "status": {"code": code},
        }

    payload = {"resourceSpans": [{
        "resource": {"attributes": [attr("service.name", "OTEL Support Agent")]},
        "scopeSpans": [{"scope": {"name": "examples/otel_example.py"}, "spans": [
            span(root_id, "", "Support request", 1, 0, 1200,
                 [attr("input", "Where is my order?")]),
            span(child_id, root_id, "track_order", 3, 100, 60,
                 [attr("input", '{"order_id": "A-1024"}'), attr("output", '{"status": "shipped"}')]),
            span(llm_id, root_id, "LLM reply", 1, 200, 900,
                 [attr("gen_ai.system", "openai"), attr("model", "gpt-4o-mini"),
                  attr("gen_ai.usage.input_tokens", 42), attr("gen_ai.usage.output_tokens", 18),
                  attr("output", "Your order will arrive tomorrow.")]),
        ]}],
    }]}

    req = urllib.request.Request(
        ENDPOINT + "/api/v1/ingest/otlp/traces", method="POST",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-API-Key": API_KEY},
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        result = json.loads(r.read() or b"{}")
    print("OTLP ingest result:", result)
    print("Open the trace in AgentOps > Traces to see the waterfall.")


if __name__ == "__main__":
    main()
