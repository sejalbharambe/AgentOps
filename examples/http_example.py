"""HTTP API example — trace an agent using only curl/urllib (no SDK).

Setup:
    export AGENTOPS_API_KEY=ao_live_...        # AgentOps dashboard > Connect Agent
    export AGENTOPS_ENDPOINT=http://localhost:8000
    python examples/http_example.py

Flow: create trace -> add nested spans -> complete. Idempotency: re-running
with the same client_trace_id / client_span_id values deduplicates instead
of duplicating records.
"""
import json, os, sys, urllib.request
from datetime import datetime, timezone, timedelta

API_KEY = os.environ.get("AGENTOPS_API_KEY")
ENDPOINT = os.environ.get("AGENTOPS_ENDPOINT", "http://localhost:8000").rstrip("/")
if not API_KEY:
    raise SystemExit("AGENTOPS_API_KEY is not set. Create a key in AgentOps > Connect Agent, then export it.")


def post(path, payload):
    req = urllib.request.Request(
        ENDPOINT + path, method="POST",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-API-Key": API_KEY},
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read() or b"{}")


def main():
    question = sys.argv[1] if len(sys.argv) > 1 else "Where is my order?"
    t0 = datetime.now(timezone.utc)
    created = post("/api/v1/ingest/traces", {
        "agent_name": "HTTP Support Agent", "framework": "http",
        "name": "Support request", "status": "running", "input": question,
        "started_at": t0.isoformat(),
    })
    trace_id = created["trace_id"]
    print("trace:", trace_id, "execution:", created["execution_id"])

    t1 = t0 + timedelta(milliseconds=100)
    tool = post(f"/api/v1/ingest/traces/{trace_id}/spans", {
        "span_type": "tool", "name": "track_order", "status": "success",
        "input": {"order_id": "A-1024"}, "output": {"status": "shipped", "eta": "tomorrow"},
        "started_at": t1.isoformat(), "completed_at": (t1 + timedelta(milliseconds=60)).isoformat(),
    })
    print("tool span:", tool["id"])

    t2 = t1 + timedelta(milliseconds=80)
    llm = post(f"/api/v1/ingest/traces/{trace_id}/spans", {
        "span_type": "llm", "name": "LLM reply", "status": "success",
        "model": "gpt-4o-mini", "prompt_tokens": 42, "completion_tokens": 18,
        "input": question, "output": "Your order will arrive tomorrow.",
        "started_at": t2.isoformat(), "completed_at": (t2 + timedelta(milliseconds=900)).isoformat(),
    })
    print("llm span:", llm["id"])

    done = post(f"/api/v1/ingest/traces/{trace_id}/complete", {
        "status": "success", "output": "Your order will arrive tomorrow.",
    })
    print("completed:", done["execution"]["id"], done["execution"]["status"])


if __name__ == "__main__":
    main()
