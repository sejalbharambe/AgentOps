"""Phase 3 tests: OpenTelemetry ingestion, test-event integrations, isolation."""
import os, sys, uuid
from datetime import datetime, timezone
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_agentops.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sdk"))

import pytest
from fastapi.testclient import TestClient
from app.main import app
from agentops_sdk import AgentOps

client = TestClient(app)
RUN = uuid.uuid4().hex[:8]
NOW = datetime.now(timezone.utc)


def H(tok): return {"Authorization": f"Bearer {tok}"}
def nano(dt): return str(int(dt.timestamp() * 1_000_000_000))


@pytest.fixture(scope="module")
def world():
    r = client.post("/api/v1/auth/signup", json={"email": f"p3-{RUN}@example.com", "password": "password-123"})
    assert r.status_code == 201, r.text
    tok = r.json()["access_token"]
    pid = client.post("/api/v1/projects", json={"name": "P3"}, headers=H(tok)).json()["id"]
    aid = client.post("/api/v1/agents", json={"project_id": pid, "name": "OTEL Agent"}, headers=H(tok)).json()["id"]
    key = client.post(f"/api/v1/projects/{pid}/api-keys", json={"name": "k"}, headers=H(tok)).json()["api_key"]
    r2 = client.post("/api/v1/auth/signup", json={"email": f"p3-other-{RUN}@example.com", "password": "password-123"})
    other = r2.json()["access_token"]
    return {"tok": tok, "pid": pid, "aid": aid, "key": key, "KH": {"X-API-Key": key}, "other": other}


@pytest.fixture(autouse=True)
def _fresh_limiter():
    import app.main as _m
    from app import ratelimit as _rl
    orig = _m._ratelimit.limiter
    _m._ratelimit.limiter = _rl.InMemoryLimiter()
    yield
    _m._ratelimit.limiter = orig


TRACE_ID = "0af7651916cd43dd8448eb211c80319c"
ROOT_ID = "b9c7c989b915b9a1"
CHILD_ID = "c8d7c989b915b9a2"
LLM_ID = "d8e7c989b915b9a3"


def otlp_payload(trace_status_error=False):
    from datetime import timedelta
    t0 = NOW
    def span(sid, parent, name, kind, offset_ms, dur_ms, attrs=None, code=1, events=None):
        return {
            "traceId": TRACE_ID, "spanId": sid, "parentSpanId": parent, "name": name, "kind": kind,
            "startTimeUnixNano": nano(t0 + timedelta(milliseconds=offset_ms)),
            "endTimeUnixNano": nano(t0 + timedelta(milliseconds=offset_ms + dur_ms)),
            "attributes": attrs or [],
            "status": {"code": code, **({"message": "boom"} if code == 2 else {})},
            **({"events": events} if events else {}),
        }
    def attr(k, v):
        if isinstance(v, bool): return {"key": k, "value": {"boolValue": v}}
        if isinstance(v, int): return {"key": k, "value": {"intValue": str(v)}}
        return {"key": k, "value": {"stringValue": str(v)}}
    spans = [
        span(ROOT_ID, "", "Research Task", 1, 0, 900, [attr("input", "Summarise AI companies")]),
        span(CHILD_ID, ROOT_ID, "Search Web", 3, 50, 300, [attr("http.method", "GET"), attr("query", "AI research")]),
        span(LLM_ID, ROOT_ID, "Generate Summary", 1, 400, 400, [
            attr("gen_ai.system", "openai"), attr("model", "gpt-4o-mini"),
            attr("gen_ai.usage.input_tokens", 120), attr("gen_ai.usage.output_tokens", 40),
            attr("output", "Summary text"),
        ]),
    ]
    return {"resourceSpans": [{
        "resource": {"attributes": [attr("service.name", "OTEL Agent"), attr("agentops.agent_id", "PLACEHOLDER")]},
        "scopeSpans": [{"scope": {"name": "agentops-otel-example"}, "spans": spans}],
    }]}


def test_otlp_ingestion_mapping(world):
    payload = otlp_payload()
    payload["resourceSpans"][0]["resource"]["attributes"][1]["value"]["stringValue"] = world["aid"]
    r = client.post("/api/v1/ingest/otlp/traces", json=payload, headers=world["KH"])
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["traces_created"] == 1 and d["spans_created"] == 3 and d["spans_duplicate"] == 0
    td = client.get(f"/api/v1/traces/{d['trace_ids'][0]}", headers=H(world["tok"])).json()
    assert td["agent_name"] == "OTEL Agent" and td["status"] == "success"
    by_name = {s["name"]: s for s in td["spans"]}
    assert by_name["Search Web"]["depth"] == 1
    assert by_name["Search Web"]["span_type"] == "http"
    llm = by_name["Generate Summary"]
    assert llm["span_type"] == "llm" and llm["model"] == "gpt-4o-mini"
    assert llm["total_tokens"] == 160 and llm["output"] == "Summary text"
    assert llm["metadata"]["gen_ai.system"] == "openai"
    # execution rolled up usage from spans
    det = client.get(f"/api/v1/executions/{td['execution_id']}", headers=H(world["tok"])).json()
    assert det["prompt_tokens"] == 120 and det["completion_tokens"] == 40 and det["model"] == "gpt-4o-mini"
    assert det["source"] == "opentelemetry"


def test_otlp_duplicate_replay_is_safe(world):
    payload = otlp_payload()
    payload["resourceSpans"][0]["resource"]["attributes"][1]["value"]["stringValue"] = world["aid"]
    r = client.post("/api/v1/ingest/otlp/traces", json=payload, headers=world["KH"])
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["traces_created"] == 0 and d["spans_duplicate"] == 3
    td = client.get(f"/api/v1/traces/{d['trace_ids'][0]}", headers=H(world["tok"])).json()
    assert len(td["spans"]) == 3  # no duplicates created


def test_otlp_validation(world):
    KH = world["KH"]
    assert client.post("/api/v1/ingest/otlp/traces", json={}, headers=KH).status_code == 422
    assert client.post("/api/v1/ingest/otlp/traces", json={"resourceSpans": []}, headers=KH).status_code == 422
    bad = otlp_payload()
    bad["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["traceId"] = "xyz"
    assert client.post("/api/v1/ingest/otlp/traces", json=bad, headers=KH).status_code == 422
    bad2 = otlp_payload()
    del bad2["resourceSpans"][0]["scopeSpans"][0]["spans"][1]["name"]
    assert client.post("/api/v1/ingest/otlp/traces", json=bad2, headers=KH).status_code == 422
    # no API key -> 401
    assert client.post("/api/v1/ingest/otlp/traces", json=otlp_payload()).status_code == 401


def test_otlp_error_span_marks_trace_failed(world):
    payload = otlp_payload()
    spans = payload["resourceSpans"][0]["scopeSpans"][0]["spans"]
    spans[2]["status"] = {"code": 2, "message": "rate limited"}
    spans[2]["events"] = [{"name": "exception", "attributes": [
        {"key": "exception.message", "value": {"stringValue": "provider timeout"}}]}]
    payload["resourceSpans"][0]["scopeSpans"][0]["spans"] = [spans[2]]
    payload["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["traceId"] = "1af7651916cd43dd8448eb211c80319c"
    r = client.post("/api/v1/ingest/otlp/traces", json=payload, headers=world["KH"])
    assert r.status_code == 200, r.text
    td = client.get(f"/api/v1/traces/{r.json()['trace_ids'][0]}", headers=H(world["tok"])).json()
    assert td["status"] == "failed"
    llm = [s for s in td["spans"] if s["span_type"] == "llm"][0]
    assert llm["status"] == "failed" and "rate limited" in (llm["error_message"] or "")


def test_otlp_cross_project_isolation(world):
    payload = otlp_payload()
    payload["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["traceId"] = "2af7651916cd43dd8448eb211c80319c"
    r = client.post("/api/v1/ingest/otlp/traces", json=payload, headers=world["KH"])
    assert r.status_code == 200
    tid = r.json()["trace_ids"][0]
    # other user cannot see the trace
    assert client.get(f"/api/v1/traces/{tid}", headers=H(world["other"])).status_code == 404
    # other user's key cannot ingest into this project (new trace under their project)
    pid2 = client.post("/api/v1/projects", json={"name": "other"}, headers=H(world["other"])).json()["id"]
    key2 = client.post(f"/api/v1/projects/{pid2}/api-keys", json={"name": "k"}, headers=H(world["other"])).json()["api_key"]
    r2 = client.post("/api/v1/ingest/otlp/traces", json=payload, headers={"X-API-Key": key2})
    assert r2.status_code == 200
    tid2 = r2.json()["trace_ids"][0]
    assert tid2 != tid
    assert client.get(f"/api/v1/traces/{tid2}", headers=H(world["tok"])).status_code == 404


def test_test_event_integration_label(world):
    r = client.post(f"/api/v1/projects/{world['pid']}/test-event",
                    json={"agent_id": world["aid"], "integration": "opentelemetry"}, headers=H(world["tok"]))
    assert r.status_code == 201, r.text
    assert "OpenTelemetry" in (r.json()["input"] or "")
    assert r.json()["source"] == "dashboard_test"
    # invalid integration rejected
    r2 = client.post(f"/api/v1/projects/{world['pid']}/test-event",
                     json={"agent_id": world["aid"], "integration": "carrier-pigeon"}, headers=H(world["tok"]))
    assert r2.status_code == 422
    # cross-user cannot test-event into another project
    r3 = client.post(f"/api/v1/projects/{world['pid']}/test-event", json={}, headers=H(world["other"]))
    assert r3.status_code == 404


def test_python_sdk_still_works(world):
    class T:
        def __call__(self, method, path, payload):
            r = client.request(method, path, json=payload, headers=world["KH"])
            assert r.status_code < 300, r.text
            return r.json()
    sdk = AgentOps(api_key=world["key"], endpoint="http://t", transport=T())
    with sdk.trace(agent_name="OTEL Agent", input="legacy still works") as ex:
        ex.record_llm_call(model="gpt-4o-mini", prompt_tokens=5, completion_tokens=5, output="ok")
        ex.set_output("ok")
    assert ex.execution_id
    det = client.get(f"/api/v1/executions/{ex.execution_id}", headers=H(world["tok"])).json()
    assert det["status"] == "success" and det["trace_id"]
