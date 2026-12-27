"""End-to-end journey test: signup -> project -> agent -> key -> SDK ingest -> analytics."""
import os, sys
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_agentops.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sdk"))

import pytest
from fastapi.testclient import TestClient
from app.main import app
from agentops_sdk import AgentOps

client = TestClient(app)


import uuid
RUN = uuid.uuid4().hex[:8]

@pytest.fixture(scope="module")
def journey():
    r = client.post("/api/v1/auth/signup", json={"email": f"journey-{RUN}@example.com", "password": "journey-password-1"})
    assert r.status_code == 201, r.text
    tok = r.json()["access_token"]
    H = {"Authorization": f"Bearer {tok}"}
    pid = client.post("/api/v1/projects", json={"name": "Support"}, headers=H).json()["id"]
    aid = client.post("/api/v1/agents", json={"project_id": pid, "name": "Support Agent"}, headers=H).json()["id"]
    key = client.post(f"/api/v1/projects/{pid}/api-keys", json={"name": "sdk"}, headers=H).json()["api_key"]
    assert key.startswith("ao_live_")
    return {"H": H, "pid": pid, "aid": aid, "key": key}


class Transport:
    def __init__(self, key): self.key = key
    def __call__(self, method, path, payload):
        r = client.request(method, path, json=payload, headers={"X-API-Key": self.key})
        assert r.status_code < 300, r.text
        return r.json()


def test_sdk_trace_appears_in_dashboard(journey):
    sdk = AgentOps(api_key=journey["key"], endpoint="http://test", transport=Transport(journey["key"]))
    with sdk.trace(agent_name="Support Agent", agent_id=journey["aid"], input="Where is my order?") as ex:
        ex.record_tool_call("track_order", input={"order_id": "A-1"}, output={"eta": "tomorrow"}, duration_ms=120)
        ex.record_llm_call(model="gpt-4o-mini", input="Where is my order?", output="Arrives tomorrow.",
                           prompt_tokens=42, completion_tokens=18, duration_ms=900)
        ex.set_output("Your order will arrive tomorrow.")
    assert ex.execution_id

    r = client.get(f"/api/v1/executions/{ex.execution_id}", headers=journey["H"])
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "success" and d["model"] == "gpt-4o-mini"
    assert d["estimated_cost"] and d["estimated_cost"] > 0
    types = [e["event_type"] for e in d["events"]]
    assert types[0] == "started" and "llm_call" in types and "tool_invocation" in types and types[-1] == "completed"

    ov = client.get("/api/v1/analytics/overview", headers=journey["H"]).json()
    assert ov["totals"]["success"] >= 1 and ov["totals"]["total_tokens"] >= 60


def test_failed_trace_and_bad_key(journey):
    sdk = AgentOps(api_key=journey["key"], endpoint="http://test", transport=Transport(journey["key"]))
    with pytest.raises(RuntimeError):
        with sdk.trace(agent_name="Support Agent", input="boom?") as ex:
            raise RuntimeError("tool exploded")
    d = client.get(f"/api/v1/executions/{ex.execution_id}", headers=journey["H"]).json()
    assert d["status"] == "failed" and "tool exploded" in d["error"]

    r = client.post("/api/v1/ingest/executions", json={"agent_name": "x"}, headers={"X-API-Key": "ao_live_wrong"})
    assert r.status_code == 401


def test_cross_user_isolation(journey):
    r = client.post("/api/v1/auth/signup", json={"email": "other@example.com", "password": "other-password-1"})
    H2 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/api/v1/projects", headers=H2).json() == []
    assert client.get("/api/v1/analytics/overview", headers=H2).json()["totals"]["executions"] == 0
