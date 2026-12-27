"""Phase 2 tests: tracing, multi-agent analytics, alerts, dashboard filters."""
import os, sys, uuid
from datetime import datetime, timezone, timedelta
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_agentops.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sdk"))

import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.database import SessionLocal
from app.models import Agent
from agentops_sdk import AgentOps

client = TestClient(app)
RUN = uuid.uuid4().hex[:8]


@pytest.fixture(autouse=True)
def _fresh_limiter():
    """Rate limiter state is process-global; reset per test so request volume
    from earlier tests cannot 429 later ones (the limiter itself is tested
    explicitly in test_security.py)."""
    import app.main as _m
    from app import ratelimit as _rl
    orig = _m._ratelimit.limiter
    _m._ratelimit.limiter = _rl.InMemoryLimiter()
    yield
    _m._ratelimit.limiter = orig
NOW = datetime.now(timezone.utc)


def H(tok): return {"Authorization": f"Bearer {tok}"}
def iso(dt): return dt.isoformat()


def make_user(tag):
    r = client.post("/api/v1/auth/signup", json={"email": f"{tag}-{RUN}@example.com", "password": "password-123"})
    assert r.status_code == 201, r.text
    return r.json()["access_token"]


@pytest.fixture(scope="module")
def world():
    tok = make_user("owner")
    pid = client.post("/api/v1/projects", json={"name": "P2"}, headers=H(tok)).json()["id"]
    a1 = client.post("/api/v1/agents", json={"project_id": pid, "name": "Research Agent"}, headers=H(tok)).json()["id"]
    a2 = client.post("/api/v1/agents", json={"project_id": pid, "name": "Support Agent"}, headers=H(tok)).json()["id"]
    key = client.post(f"/api/v1/projects/{pid}/api-keys", json={"name": "k"}, headers=H(tok)).json()["api_key"]
    return {"tok": tok, "pid": pid, "a1": a1, "a2": a2, "key": key, "KH": {"X-API-Key": key}}


@pytest.fixture(scope="module")
def tok_other():
    return make_user("other2")


class KeyTransport:
    def __init__(self, key): self.key = key
    def __call__(self, method, path, payload):
        r = client.request(method, path, json=payload, headers={"X-API-Key": self.key})
        assert r.status_code < 300, r.text
        return r.json()


# ---------------- tracing ----------------
def test_sdk_nested_trace_end_to_end(world):
    sdk = AgentOps(api_key=world["key"], endpoint="http://t", transport=KeyTransport(world["key"]))
    with sdk.trace("Research Task", agent_id=world["a1"], input="Summarise AI companies") as trace:
        with trace.span("Search Web", span_type="tool") as outer:
            with trace.span("HTTP GET", span_type="http") as inner:
                inner.set_output("200 OK · 3 results")
            outer.set_output({"results": 3})
        with trace.span("Generate Summary", span_type="llm") as llm:
            llm.set_model_usage(model="gpt-4o-mini", prompt_tokens=120, completion_tokens=40)
            llm.set_output("Summary text")
        trace.set_output("Summary text")
    assert trace.trace_id and trace.execution_id

    d = client.get(f"/api/v1/traces/{trace.trace_id}", headers=H(world["tok"])).json()
    assert d["status"] == "success" and d["agent_name"] == "Research Agent"
    by_name = {s["name"]: s for s in d["spans"]}
    assert by_name["HTTP GET"]["depth"] == 1 and by_name["HTTP GET"]["parent_span_id"] == by_name["Search Web"]["id"]
    assert by_name["Generate Summary"]["span_type"] == "llm"
    assert by_name["Generate Summary"]["total_tokens"] == 160
    assert by_name["Generate Summary"]["estimated_cost"] is not None  # gpt-4o-mini priced
    timeline_types = [e["event_type"] for e in d["execution"]["events"]] if "events" in d["execution"] else []
    det = client.get(f"/api/v1/executions/{trace.execution_id}", headers=H(world["tok"])).json()
    types = [e["event_type"] for e in det["events"]]
    assert types[0] == "started" and "llm_call" in types and "tool_invocation" in types and types[-1] == "completed"
    return trace


def test_trace_child_first_arrival_adoption(world):
    KH = world["KH"]
    tr = client.post("/api/v1/ingest/traces", json={
        "agent_id": world["a1"], "name": "Child-first", "status": "running", "input": "x",
        "client_trace_id": f"cf-{RUN}", "started_at": iso(NOW)}, headers=KH).json()
    tid = tr["trace_id"]
    # grandchild arrives before child and root exist
    gc = client.post(f"/api/v1/ingest/traces/{tid}/spans", json={
        "client_span_id": "gc1", "parent_client_span_id": "child1", "span_type": "http",
        "name": "grandchild", "status": "success", "started_at": iso(NOW)}, headers=KH)
    assert gc.status_code == 201
    ch = client.post(f"/api/v1/ingest/traces/{tid}/spans", json={
        "client_span_id": "child1", "parent_client_span_id": "root1", "span_type": "tool",
        "name": "child", "status": "success", "started_at": iso(NOW + timedelta(milliseconds=5))}, headers=KH)
    assert ch.status_code == 201
    root = client.post(f"/api/v1/ingest/traces/{tid}/spans", json={
        "client_span_id": "root1", "span_type": "custom", "name": "root",
        "status": "success", "started_at": iso(NOW)}, headers=KH)
    assert root.status_code == 201
    d = client.get(f"/api/v1/traces/{tid}", headers=H(world["tok"])).json()
    by_name = {s["name"]: s for s in d["spans"]}
    assert by_name["root"]["depth"] == 0 and by_name["child"]["depth"] == 1 and by_name["grandchild"]["depth"] == 2
    assert by_name["grandchild"]["parent_span_id"] == by_name["child"]["id"]
    # span dedupe replay
    again = client.post(f"/api/v1/ingest/traces/{tid}/spans", json={
        "client_span_id": "root1", "span_type": "custom", "name": "root", "status": "success"}, headers=KH)
    assert again.status_code == 200 and again.json()["id"] == root.json()["id"]
    # trace dedupe replay
    replay = client.post("/api/v1/ingest/traces", json={
        "agent_id": world["a1"], "name": "Child-first", "client_trace_id": f"cf-{RUN}"}, headers=KH)
    assert replay.status_code == 200 and replay.json()["trace_id"] == tid
    # complete twice -> 409; span after complete -> 409
    assert client.post(f"/api/v1/ingest/traces/{tid}/complete", json={"status": "success", "output": "ok"}, headers=KH).status_code == 200
    assert client.post(f"/api/v1/ingest/traces/{tid}/complete", json={"status": "success"}, headers=KH).status_code == 409
    assert client.post(f"/api/v1/ingest/traces/{tid}/spans", json={
        "client_span_id": "late1", "span_type": "custom", "name": "late"}, headers=KH).status_code == 409


def test_span_usage_rolls_up_to_execution(world):
    """Trace-mode SDK reports tokens on spans, not the execution. On
    completion the execution row must inherit summed span usage + model so
    agent/dashboard aggregates (which read execution rows) are correct."""
    sdk = AgentOps(api_key=world["key"], endpoint="http://t", transport=KeyTransport(world["key"]))
    with sdk.trace("usage-rollup", agent_id=world["a1"], input="q") as trace:
        with trace.span("LLM step", span_type="llm") as s:
            s.set_model_usage(model="gpt-4o-mini", prompt_tokens=70, completion_tokens=30)
            s.set_output("ok")
        trace.set_output("ok")
    det = client.get(f"/api/v1/executions/{trace.execution_id}", headers=H(world["tok"])).json()
    assert det["prompt_tokens"] == 70 and det["completion_tokens"] == 30
    assert det["model"] == "gpt-4o-mini" and det["estimated_cost"] is not None
    stats = client.get(f"/api/v1/agents/{world['a1']}/analytics?days=7", headers=H(world["tok"])).json()["stats"]
    assert stats["total_tokens"] >= 100


def test_legacy_events_mirror_to_spans(world):
    KH = world["KH"]
    created = client.post("/api/v1/ingest/executions", json={
        "agent_id": world["a2"], "status": "running", "input": "legacy hi"}, headers=KH).json()
    eid = created["execution_id"]
    client.post(f"/api/v1/ingest/executions/{eid}/events", json={
        "event_type": "llm_call", "name": "LLM call — gpt-4o", "input": "legacy hi",
        "output": "hello", "duration_ms": 300, "status": "success",
        "metadata": {"model": "gpt-4o"}}, headers=KH)
    client.post(f"/api/v1/ingest/executions/{eid}/complete", json={"status": "success", "output": "hello"}, headers=KH)
    d = client.get(f"/api/v1/executions/{eid}", headers=H(world["tok"])).json()
    assert d["trace_id"]
    td = client.get(f"/api/v1/traces/{d['trace_id']}", headers=H(world["tok"])).json()
    llm_spans = [s for s in td["spans"] if s["span_type"] == "llm"]
    assert llm_spans and llm_spans[0]["model"] == "gpt-4o"


def test_trace_cross_project_isolation(world, tok_other):
    KH = world["KH"]
    tr = client.post("/api/v1/ingest/traces", json={"agent_id": world["a1"], "name": "iso", "input": "x"}, headers=KH).json()
    tid = tr["trace_id"]
    assert client.get(f"/api/v1/traces/{tid}", headers=H(tok_other)).status_code == 404
    sp = client.post(f"/api/v1/ingest/traces/{tid}/spans", json={"name": "s"}, headers=KH).json()
    assert client.get(f"/api/v1/spans/{sp['id']}", headers=H(tok_other)).status_code == 404
    assert client.get(f"/api/v1/spans/{sp['id']}", headers=H(world["tok"])).status_code == 200
    # other user's key cannot add spans to this trace
    pid2 = client.post("/api/v1/projects", json={"name": "other"}, headers=H(tok_other)).json()["id"]
    key2 = client.post(f"/api/v1/projects/{pid2}/api-keys", json={"name": "k"}, headers=H(tok_other)).json()["api_key"]
    assert client.post(f"/api/v1/ingest/traces/{tid}/spans", json={"name": "evil"}, headers={"X-API-Key": key2}).status_code == 404
    assert client.get(f"/api/v1/traces", headers=H(tok_other)).json()["total"] == 0


# ---------------- multi-agent analytics ----------------
def _seed_executions(world):
    KH = world["KH"]
    def one(agent, status, when, tokens=100, model="gpt-4o-mini", dur=500):
        body = {"agent_id": agent, "status": status, "input": "q", "output": "a", "model": model,
                "started_at": iso(when), "duration_ms": dur}
        if status != "running":
            body["prompt_tokens"] = tokens; body["completion_tokens"] = 20
        return client.post("/api/v1/ingest/executions", json=body, headers=KH).json()["execution_id"]
    one(world["a1"], "success", NOW - timedelta(days=30))           # old, outside 7d window
    one(world["a1"], "success", NOW - timedelta(hours=2), tokens=200)
    one(world["a1"], "failed", NOW - timedelta(hours=1), tokens=50)
    one(world["a2"], "success", NOW - timedelta(hours=3), tokens=300, model="unknown-model-x")


def test_agent_analytics_and_date_filter(world):
    before = client.get(f"/api/v1/agents/{world['a1']}/analytics?days=7", headers=H(world["tok"])).json()["stats"]
    _seed_executions(world)
    r = client.get(f"/api/v1/agents/{world['a1']}/analytics?days=7", headers=H(world["tok"]))
    assert r.status_code == 200
    d = r.json()
    # exactly the two in-window seeded executions are added (30d-old one excluded by the window)
    assert d["stats"]["executions"] == before["executions"] + 2
    assert d["stats"]["successful_executions"] == before["successful_executions"] + 1
    assert d["stats"]["failed_executions"] == before["failed_executions"] + 1
    assert d["stats"]["total_tokens"] == (before["total_tokens"] or 0) + 290  # (200+20)+(50+20)
    assert any(m["model"] == "gpt-4o-mini" for m in d["models"])
    assert len(d["recent_errors"]) >= 1
    assert len(d["series"]) == 8  # today + previous 7 days window span


def test_agent_compare(world, tok_other):
    r = client.get(f"/api/v1/analytics/agents/compare?agent_ids={world['a1']},{world['a2']}&days=7", headers=H(world["tok"]))
    assert r.status_code == 200
    items = {i["agent"]["id"]: i for i in r.json()["items"]}
    # seeded in the analytics test: a1 got +1 success/+1 failed in-window; a2 got +1 success (unknown model)
    assert items[world["a1"]]["stats"]["failed_executions"] >= 1
    assert items[world["a2"]]["stats"]["successful_executions"] >= 1
    # unknown model -> that execution contributes no cost; tokens still counted when reported
    assert items[world["a2"]]["stats"]["total_tokens"] >= 320
    # cross-user compare rejected
    assert client.get(f"/api/v1/analytics/agents/compare?agent_ids={world['a1']}", headers=H(tok_other)).status_code == 404
    # analytics of other's agent rejected
    assert client.get(f"/api/v1/agents/{world['a1']}/analytics", headers=H(tok_other)).status_code == 404


def test_agent_list_stats_and_filters(world):
    agents = client.get(f"/api/v1/agents?project_id={world['pid']}", headers=H(world["tok"])).json()
    a1 = [a for a in agents if a["id"] == world["a1"]][0]
    assert a1["successful_executions"] >= 1 and a1["integration_type"] == "custom"
    assert a1["status"] in ("active", "idle", "inactive")  # derived from telemetry timestamps


# ---------------- alerts ----------------
def _make_rule(world, **over):
    body = {"name": "rule", "condition_type": "execution_failure", "severity": "critical", "cooldown_minutes": 0}
    body.update(over)
    r = client.post(f"/api/v1/projects/{world['pid']}/alert-rules", json=body, headers=H(world["tok"]))
    assert r.status_code == 201, r.text
    return r.json()


def _fail_execution(world, agent, when=None):
    KH = world["KH"]
    created = client.post("/api/v1/ingest/executions", json={
        "agent_id": agent, "status": "running", "input": "boom?", "started_at": iso(when or datetime.now(timezone.utc))}, headers=KH).json()
    eid = created["execution_id"]
    r = client.post(f"/api/v1/ingest/executions/{eid}/complete",
                    json={"status": "failed", "error": "tool exploded", "duration_ms": 100}, headers=KH)
    assert r.status_code == 200, r.text
    return eid


def test_alert_rule_validation(world):
    bad = client.post(f"/api/v1/projects/{world['pid']}/alert-rules",
                      json={"name": "x", "condition_type": "duration_above"}, headers=H(world["tok"]))
    assert bad.status_code == 422  # threshold required
    bad2 = client.post(f"/api/v1/projects/{world['pid']}/alert-rules",
                       json={"name": "x", "condition_type": "nonsense"}, headers=H(world["tok"]))
    assert bad2.status_code == 422


def test_failure_alert_lifecycle(world, tok_other):
    rule = _make_rule(world, name="any failure")
    eid = _fail_execution(world, world["a2"])
    alerts = client.get(f"/api/v1/alerts?project_id={world['pid']}&severity=critical", headers=H(world["tok"])).json()
    mine = [a for a in alerts["items"] if a["rule_id"] == rule["id"]]
    assert len(mine) == 1 and mine[0]["execution_id"] == eid and mine[0]["is_read"] is False
    assert mine[0]["email_status"] == "skipped"  # email not enabled on rule
    assert client.get("/api/v1/alerts/unread-count?project_id=" + world["pid"], headers=H(world["tok"])).json()["count"] >= 1
    # dedupe: re-evaluating the same execution does not duplicate
    from app.main import _evaluate_execution_alerts
    from app.database import SessionLocal
    from app.models import Execution
    db = SessionLocal()
    _evaluate_execution_alerts(db, db.query(Execution).filter(Execution.id == eid).first())
    db.close()
    mine2 = [a for a in client.get(f"/api/v1/alerts?project_id={world['pid']}", headers=H(world["tok"])).json()["items"] if a["rule_id"] == rule["id"]]
    assert len(mine2) == 1
    # read/unread
    assert client.patch(f"/api/v1/alerts/{mine[0]['id']}/read", json={"read": True}, headers=H(world["tok"])).status_code == 200
    unread_after = client.get(f"/api/v1/alerts?project_id={world['pid']}&unread_only=true", headers=H(world["tok"])).json()
    all_after = client.get(f"/api/v1/alerts?project_id={world['pid']}", headers=H(world["tok"])).json()
    assert unread_after["total"] == all_after["total"] - 1
    assert all(a["id"] != mine[0]["id"] for a in unread_after["items"])
    # cross-user cannot read/touch
    assert client.patch(f"/api/v1/alerts/{mine[0]['id']}/read", json={"read": True}, headers=H(tok_other)).status_code == 404
    assert client.patch(f"/api/v1/alert-rules/{rule['id']}", json={"enabled": False}, headers=H(tok_other)).status_code == 404
    assert client.get(f"/api/v1/projects/{world['pid']}/alert-rules", headers=H(tok_other)).status_code == 404
    # disable rule -> no new alerts; delete works for owner
    client.patch(f"/api/v1/alert-rules/{rule['id']}", json={"enabled": False}, headers=H(world["tok"]))
    _fail_execution(world, world["a2"])
    mine3 = [a for a in client.get(f"/api/v1/alerts?project_id={world['pid']}&limit=200", headers=H(world["tok"])).json()["items"] if a["rule_id"] == rule["id"]]
    assert len(mine3) == 1
    assert client.delete(f"/api/v1/alert-rules/{rule['id']}", headers=H(world["tok"])).status_code == 200
    assert client.get(f"/api/v1/projects/{world['pid']}/alert-rules", headers=H(world["tok"])).json() == \
           [r for r in client.get(f"/api/v1/projects/{world['pid']}/alert-rules", headers=H(world["tok"])).json() if r["id"] != rule["id"]]


def test_consecutive_failures_and_cooldown(world):
    rule = _make_rule(world, name="2 in a row", condition_type="consecutive_failures", threshold_count=2, cooldown_minutes=60)
    _fail_execution(world, world["a1"])
    e2 = _fail_execution(world, world["a1"])
    items = [a for a in client.get(f"/api/v1/alerts?project_id={world['pid']}&limit=200", headers=H(world["tok"])).json()["items"] if a["rule_id"] == rule["id"]]
    assert len(items) == 1 and items[0]["execution_id"] == e2 and "consecutive" in items[0]["title"]
    # third failure within cooldown -> suppressed
    _fail_execution(world, world["a1"])
    items = [a for a in client.get(f"/api/v1/alerts?project_id={world['pid']}&limit=200", headers=H(world["tok"])).json()["items"] if a["rule_id"] == rule["id"]]
    assert len(items) == 1


def test_duration_cost_tokens_rules(world):
    rule_dur = _make_rule(world, name="slow", condition_type="duration_above", threshold_value=1000)
    rule_tok = _make_rule(world, name="tok", condition_type="tokens_above", threshold_value=500)
    rule_cost = _make_rule(world, name="cost", condition_type="cost_above", threshold_value=0.000001)
    KH = world["KH"]
    # slow + many tokens + priced model -> all three fire
    client.post("/api/v1/ingest/executions", json={
        "agent_id": world["a1"], "status": "success", "input": "q", "output": "a", "model": "gpt-4o-mini",
        "prompt_tokens": 800, "completion_tokens": 100, "duration_ms": 5000}, headers=KH)
    # unknown model -> cost unavailable, cost rule must NOT fire
    client.post("/api/v1/ingest/executions", json={
        "agent_id": world["a1"], "status": "success", "input": "q", "output": "a", "model": "no-such-model",
        "prompt_tokens": 10, "completion_tokens": 10, "duration_ms": 5000}, headers=KH)
    items = client.get(f"/api/v1/alerts?project_id={world['pid']}&limit=200", headers=H(world["tok"])).json()["items"]
    assert any(a["rule_id"] == rule_dur["id"] for a in items)
    assert any(a["rule_id"] == rule_tok["id"] for a in items)
    cost_alerts = [a for a in items if a["rule_id"] == rule_cost["id"]]
    assert len(cost_alerts) == 1  # only the priced execution


def test_rule_scoped_to_single_agent(world):
    rule = _make_rule(world, name="a2 only", agent_id=world["a2"])
    _fail_execution(world, world["a1"])  # other agent -> no alert for this rule
    items = [a for a in client.get(f"/api/v1/alerts?project_id={world['pid']}&limit=200", headers=H(world["tok"])).json()["items"] if a["rule_id"] == rule["id"]]
    assert items == []


def test_inactivity_alert(world):
    rule = _make_rule(world, name="inactive 1h", condition_type="agent_inactivity", threshold_value=1, cooldown_minutes=0)
    db = SessionLocal()
    ag = db.query(Agent).filter(Agent.id == world["a2"]).first()
    ag.last_seen_at = datetime.now(timezone.utc) - timedelta(hours=5)
    db.commit(); db.close()
    # lazy evaluation on alerts read
    items = [a for a in client.get(f"/api/v1/alerts?project_id={world['pid']}&limit=200", headers=H(world["tok"])).json()["items"] if a["rule_id"] == rule["id"]]
    assert len(items) == 1 and "inactive" in items[0]["title"].lower()
    # second read: deduped (same day key)
    items2 = [a for a in client.get(f"/api/v1/alerts?project_id={world['pid']}&limit=200", headers=H(world["tok"])).json()["items"] if a["rule_id"] == rule["id"]]
    assert len(items2) == 1


def test_email_status_honesty(world, monkeypatch):
    rule = _make_rule(world, name="email fail", email_enabled=True)
    _fail_execution(world, world["a1"])
    items = [a for a in client.get(f"/api/v1/alerts?project_id={world['pid']}&limit=200", headers=H(world["tok"])).json()["items"] if a["rule_id"] == rule["id"]]
    assert items and items[0]["email_status"] == "not_configured"  # no SMTP configured -> never claims sent

    sent = {}
    class FakeSMTP:
        def __init__(self, host, port, timeout=None): sent["host"] = host
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): pass
        def login(self, u, p): pass
        def send_message(self, msg): sent["to"] = msg["To"]; sent["subject"] = msg["Subject"]
    import smtplib
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr("app.config.SMTP_HOST", "smtp.example.com")
    rule2 = _make_rule(world, name="email ok", email_enabled=True)
    _fail_execution(world, world["a1"])
    items2 = [a for a in client.get(f"/api/v1/alerts?project_id={world['pid']}&limit=200", headers=H(world["tok"])).json()["items"] if a["rule_id"] == rule2["id"]]
    assert items2 and items2[0]["email_status"] == "sent" and sent.get("to")


def test_notification_preferences(world):
    r = client.patch("/api/v1/notification-preferences", json={"email_enabled": True, "email_address": "owner@example.com"}, headers=H(world["tok"]))
    assert r.status_code == 200 and r.json()["email_address"] == "owner@example.com"
    got = client.get("/api/v1/notification-preferences", headers=H(world["tok"])).json()
    assert got["email_enabled"] is True


# ---------------- dashboard & execution filters ----------------
def test_overview_date_filters_and_active_agents(world):
    # self-seed so the test is order-independent
    client.post("/api/v1/ingest/executions", json={
        "agent_id": world["a1"], "status": "success", "input": "old", "started_at": iso(NOW - timedelta(days=20))}, headers=world["KH"])
    client.post("/api/v1/ingest/executions", json={
        "agent_id": world["a1"], "status": "success", "input": "new", "started_at": iso(NOW - timedelta(hours=1))}, headers=world["KH"])
    d1 = client.get("/api/v1/analytics/overview?days=1", headers=H(world["tok"])).json()
    d30 = client.get("/api/v1/analytics/overview?days=30", headers=H(world["tok"])).json()
    assert d30["totals"]["executions"] > d1["totals"]["executions"]  # 30d-old execution only in wider window
    assert "active_agents" in d30["totals"] and "connected_agents" in d30["totals"]
    assert "recent_alerts" in d30
    assert d1["series"] and len(d1["series"]) <= 25  # hourly buckets for 24h
    custom = client.get("/api/v1/analytics/overview", params={"date_from": iso(NOW - timedelta(hours=2)), "date_to": iso(NOW)}, headers=H(world["tok"])).json()
    assert custom["totals"]["executions"] >= 1


def test_execution_advanced_filters(world):
    sdk = AgentOps(api_key=world["key"], endpoint="http://t", transport=KeyTransport(world["key"]))
    with sdk.trace("filterable", agent_id=world["a1"], input="filter-keyword-xyz") as trace:
        with trace.span("LLM step", span_type="llm") as s:
            s.set_model_usage(model="gpt-4o-mini", prompt_tokens=5, completion_tokens=5)
            s.set_output("ok")
        trace.set_output("ok")
    by_trace = client.get(f"/api/v1/executions?trace_id={trace.trace_id}", headers=H(world["tok"])).json()
    assert by_trace["total"] == 1 and by_trace["items"][0]["id"] == trace.execution_id
    by_model = client.get("/api/v1/executions?model=gpt-4o-mini&limit=200", headers=H(world["tok"])).json()
    assert by_model["total"] >= 1
    by_span = client.get("/api/v1/executions?span_type=llm&limit=200", headers=H(world["tok"])).json()
    assert any(i["id"] == trace.execution_id for i in by_span["items"])
    errs = client.get("/api/v1/executions?has_error=true&limit=200", headers=H(world["tok"])).json()
    assert all(i["status"] == "failed" or i.get("error") for i in errs["items"])
    # pagination sanity
    page = client.get("/api/v1/executions?limit=2&offset=0", headers=H(world["tok"])).json()
    assert len(page["items"]) <= 2 and page["total"] >= 2
