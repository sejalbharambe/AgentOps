"""Phase 5 tests: anomaly detection, insights, health score, cost/performance
intelligence, trends, isolation, optional AI explanations + redaction."""
import json, os, sys, uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_agentops.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi.testclient import TestClient
from app.main import app
import app.main as main_module
import app.config as config_module
import app.ai_explain as ai_module
from app.database import SessionLocal
from app.models import Trace, Span
from app.intelligence import compute_health, detect_anomalies, percentile
from app.pricing import estimate_cost

client = TestClient(app)
RUN = uuid.uuid4().hex[:8]
NOW = datetime.now(timezone.utc)


def H(tok): return {"Authorization": f"Bearer {tok}"}


def make_user(tag):
    r = client.post("/api/v1/auth/signup", json={"email": f"{tag}-{RUN}@example.com", "password": "password-123"})
    assert r.status_code == 201, r.text
    return r.json()["access_token"]


@pytest.fixture(scope="module")
def world():
    tok = make_user("intel5")
    pid = client.post("/api/v1/projects", json={"name": "Intel Project"}, headers=H(tok)).json()["id"]
    key = client.post(f"/api/v1/projects/{pid}/api-keys", json={"name": "k"}, headers=H(tok)).json()["api_key"]
    KH = {"X-API-Key": key}
    agents = {}
    for name in ("Volatile Agent", "Calm Agent", "New Agent"):
        a = client.post("/api/v1/agents", json={"name": name, "project_id": pid}, headers=H(tok)).json()
        agents[name] = a["id"]

    def seed(agent_id, count, days_range, *, status="success", duration=1000, prompt=60, completion=40,
             model="gpt-4o-mini", error=None):
        lo, hi = days_range
        for i in range(count):
            frac = i / max(1, count - 1)
            when = NOW - timedelta(days=lo + (hi - lo) * frac)
            r = client.post("/api/v1/ingest/executions", json={
                "agent_id": agent_id, "status": status, "input": "q", "model": model,
                "prompt_tokens": prompt, "completion_tokens": completion,
                "duration_ms": duration, "started_at": when.isoformat(),
                "error": error}, headers=KH)
            assert r.status_code == 201, r.text

    # Volatile: healthy baseline (7.5-13.5d ago), degraded current window (0.5-6.5d),
    # plus older seeds (32-44d) so 30-day performance comparisons have a previous window.
    seed(agents["Volatile Agent"], 30, (32.0, 44.0))
    seed(agents["Volatile Agent"], 30, (7.5, 13.5))
    seed(agents["Volatile Agent"], 15, (0.5, 6.5), duration=3000, prompt=120, completion=80)
    seed(agents["Volatile Agent"], 15, (0.5, 6.5), status="failed", duration=3000, prompt=120, completion=80,
         error="Upstream timeout after 503 ms")
    # Calm: identical behaviour in both windows
    seed(agents["Calm Agent"], 30, (7.5, 13.5))
    seed(agents["Calm Agent"], 30, (0.5, 6.5))
    # New: too little data for reliable statistics
    seed(agents["New Agent"], 3, (0.5, 2.5))
    # One unpriced-model execution (cost must stay unavailable, never invented)
    r = client.post("/api/v1/ingest/executions", json={
        "agent_id": agents["Calm Agent"], "status": "success", "model": "mystery-model-9000",
        "prompt_tokens": 500, "completion_tokens": 500, "duration_ms": 900,
        "started_at": (NOW - timedelta(days=1)).isoformat()}, headers=KH)
    assert r.status_code == 201, r.text

    return {"tok": tok, "pid": pid, "KH": KH, "agents": agents}


@pytest.fixture(autouse=True)
def _fresh_limiter():
    from app import ratelimit as _rl
    orig = main_module._ratelimit.limiter
    main_module._ratelimit.limiter = _rl.InMemoryLimiter()
    yield
    main_module._ratelimit.limiter = orig


# ---------------- pure engine unit tests ----------------
def _row(status="success", duration_ms=1000, prompt=60, completion=40, cost=0.001, model="gpt-4o-mini", error=None):
    return NS(status=status, duration_ms=duration_ms, prompt_tokens=prompt, completion_tokens=completion,
              estimated_cost=cost, model=model, error=error)


def test_percentile_and_health_math():
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert percentile([], 95) is None
    cur = [_row() for _ in range(20)]
    base = [_row() for _ in range(20)]
    h = compute_health(cur, base)
    assert h["status"] == "scored" and h["score"] == 100.0
    # doubling durations/tokens/cost zeroes the three trend factors:
    # score = (100*40 + 0*20 + 0*20 + 0*20) / 100 = 40
    cur2 = [_row(duration_ms=2000, prompt=120, completion=80, cost=0.002) for _ in range(20)]
    h2 = compute_health(cur2, base)
    assert h2["score"] == 40.0
    by_name = {f["name"]: f for f in h2["factors"]}
    assert by_name["latency_trend"]["score"] == 0.0 and by_name["success_rate"]["score"] == 100.0
    # insufficient data -> no score, ever
    h3 = compute_health([_row() for _ in range(3)], base)
    assert h3["status"] == "insufficient_data" and h3["score"] is None


def test_detector_insufficient_data_guard():
    findings, insufficient = detect_anomalies([_row(status="failed") for _ in range(3)],
                                              [_row() for _ in range(30)], [], [], "Tiny")
    assert findings == [] and "failure_rate" in insufficient


def test_unknown_model_pricing_is_none():
    assert estimate_cost("mystery-model-9000", 100, 100) is None
    assert estimate_cost("gpt-4o-mini", 1_000_000, 0) == pytest.approx(0.15)


# ---------------- anomaly detection ----------------
def test_anomaly_detection_and_dedupe(world):
    tok, vol = world["tok"], world["agents"]["Volatile Agent"]
    r = client.post("/api/v1/intelligence/evaluate", json={"agent_id": vol}, headers=H(tok))
    assert r.status_code == 200, r.text
    res = r.json()["results"][0]
    assert res["anomalies_created"] >= 2  # failure_rate + duration at minimum
    det = client.get(f"/api/v1/anomalies?agent_id={vol}&status=all&limit=50", headers=H(tok)).json()
    detectors = {a["detector"]: a for a in det["items"]}
    assert "failure_rate" in detectors and detectors["failure_rate"]["severity"] == "high"
    assert detectors["failure_rate"]["metrics"]["current_failure_rate"] == pytest.approx(0.5)
    assert "duration" in detectors and "repeated_errors" in detectors
    # re-evaluation must not duplicate open findings
    r2 = client.post("/api/v1/intelligence/evaluate", json={"agent_id": vol}, headers=H(tok))
    assert r2.json()["results"][0]["anomalies_created"] == 0
    det2 = client.get(f"/api/v1/anomalies?agent_id={vol}&status=all&limit=50", headers=H(tok)).json()
    assert det2["total"] == det["total"]
    # explanations carry measured numbers, not vague claims
    assert "50.0%" in detectors["failure_rate"]["explanation"]


def test_calm_agent_no_false_anomalies(world):
    tok, calm = world["tok"], world["agents"]["Calm Agent"]
    client.post("/api/v1/intelligence/evaluate", json={"agent_id": calm}, headers=H(tok))
    det = client.get(f"/api/v1/anomalies?agent_id={calm}&status=all", headers=H(tok)).json()
    assert det["total"] == 0


def test_low_volume_agent_skipped(world):
    tok, new = world["tok"], world["agents"]["New Agent"]
    r = client.post("/api/v1/intelligence/evaluate", json={"agent_id": new}, headers=H(tok))
    res = r.json()["results"][0]
    assert res["anomalies_created"] == 0
    assert "failure_rate" in res["insufficient_data_detectors"]
    assert res["health"]["status"] == "insufficient_data" and res["health"]["score"] is None


def test_anomaly_dismiss_and_isolation(world):
    tok, vol = world["tok"], world["agents"]["Volatile Agent"]
    items = client.get(f"/api/v1/anomalies?agent_id={vol}&status=open&limit=5", headers=H(tok)).json()["items"]
    assert items
    target = items[0]
    r = client.post(f"/api/v1/anomalies/{target['id']}/dismiss", headers=H(tok))
    assert r.status_code == 200 and r.json()["status"] == "dismissed"
    still = client.get(f"/api/v1/anomalies/{target['id']}", headers=H(tok)).json()
    assert still["status"] == "dismissed"
    outsider = make_user("outsider5")
    assert client.get(f"/api/v1/anomalies/{target['id']}", headers=H(outsider)).status_code == 404
    assert client.get(f"/api/v1/anomalies?agent_id={vol}", headers=H(outsider)).status_code == 404
    leaked = client.get("/api/v1/anomalies?status=all&limit=50", headers=H(outsider)).json()
    assert leaked["total"] == 0


# ---------------- insights ----------------
def test_insights_generation_dismiss_filter(world):
    tok, vol = world["tok"], world["agents"]["Volatile Agent"]
    items = client.get(f"/api/v1/insights?agent_id={vol}&status=all&limit=50", headers=H(tok)).json()["items"]
    cats = {i["category"] for i in items}
    assert "failures" in cats and "cost" in cats
    failure_insight = next(i for i in items if i["category"] == "failures")
    assert failure_insight["kind"] == "measured"
    assert failure_insight["evidence"]["current_failure_rate"] == pytest.approx(0.5)
    assert failure_insight["agent_name"] == "Volatile Agent"
    cost_insight = next(i for i in items if i["category"] == "cost")
    assert cost_insight["kind"] == "estimate"  # pricing-derived, labelled as such
    # filter works
    only_cost = client.get(f"/api/v1/insights?agent_id={vol}&category=cost&status=all", headers=H(tok)).json()["items"]
    assert only_cost and all(i["category"] == "cost" for i in only_cost)
    # dismiss works and is visible on single fetch
    r = client.post(f"/api/v1/insights/{failure_insight['id']}/dismiss", headers=H(tok))
    assert r.status_code == 200 and r.json()["status"] == "dismissed"
    # duplicate evaluation does not recreate the failures insight in same window
    client.post("/api/v1/intelligence/evaluate", json={"agent_id": vol}, headers=H(tok))
    again = client.get(f"/api/v1/insights?agent_id={vol}&category=failures&status=all", headers=H(tok)).json()
    assert again["total"] == 1


# ---------------- health ----------------
def test_health_endpoint_and_overview(world):
    tok, calm, new = world["tok"], world["agents"]["Calm Agent"], world["agents"]["New Agent"]
    h = client.get(f"/api/v1/agents/{calm}/health", headers=H(tok)).json()
    assert h["health"]["status"] == "scored" and h["health"]["score"] == 100.0
    assert h["snapshots"], "a health snapshot should have been recorded by evaluation"
    h2 = client.get(f"/api/v1/agents/{new}/health", headers=H(tok)).json()
    assert h2["health"]["status"] == "insufficient_data" and h2["health"]["score"] is None
    overview = client.get("/api/v1/analytics/health", headers=H(tok)).json()
    by_name = {a["agent_name"]: a for a in overview["agents"]}
    assert by_name["Calm Agent"]["score"] == 100.0
    assert by_name["New Agent"]["status"] == "insufficient_data"
    assert overview["insufficient_data_count"] >= 1


# ---------------- cost + performance + trends ----------------
def test_cost_intelligence(world):
    tok = world["tok"]
    d = client.get("/api/v1/analytics/cost-intelligence?days=30", headers=H(tok)).json()
    assert d["cost_available"] is True and d["totals"]["executions"] >= 90
    assert d["totals"]["unpriced_executions"] >= 1  # mystery-model execution counted, not priced
    models = {m["model"]: m for m in d["per_model"]}
    assert "gpt-4o-mini" in models and models["gpt-4o-mini"]["estimated_cost"] > 0
    assert "mystery-model-9000" not in models
    rec_types = {r["type"] for r in d["recommendations"]}
    assert "failed_execution_spend" in rec_types
    failed_rec = next(r for r in d["recommendations"] if r["type"] == "failed_execution_spend")
    assert failed_rec["potential_savings_usd"] > 0 and failed_rec["savings_kind"] == "failed_spend_upper_bound"
    assert d["expensive_traces"], "priced executions should surface as expensive traces"
    scoped = client.get(f"/api/v1/analytics/cost-intelligence?days=30&agent_id={world['agents']['Calm Agent']}", headers=H(tok)).json()
    assert all(a["agent_name"] == "Calm Agent" for a in scoped["per_agent"])


def test_performance_intelligence(world):
    tok, pid, vol = world["tok"], world["pid"], world["agents"]["Volatile Agent"]
    db = SessionLocal()
    traces = db.query(Trace).filter(Trace.agent_id == vol).limit(6).all()
    assert len(traces) >= 6
    for i, t in enumerate(traces):
        db.add(Span(trace_id=t.id, project_id=pid, span_type="tool", name="search",
                    status="failed", duration_ms=800, error_message="boom",
                    started_at=NOW - timedelta(days=1, hours=i)))
    for i, t in enumerate(traces[:3]):
        db.add(Span(trace_id=t.id, project_id=pid, span_type="llm", name="chat completion",
                    status="success", duration_ms=5000, model="gpt-4o-mini",
                    prompt_tokens=120, completion_tokens=80, started_at=NOW - timedelta(days=1, hours=i)))
    db.commit(); db.close()

    d = client.get(f"/api/v1/analytics/performance-intelligence?days=30&agent_id={vol}", headers=H(tok)).json()
    ops = {(o["span_type"], o["name"]): o for o in d["operations"]}
    assert ("tool", "search") in ops and ops[("tool", "search")]["failure_rate"] == 1.0
    assert any(o["name"] == "search" for o in d["failure_hotspots"])
    assert d["comparison"]["available"] is True
    assert d["llm_by_model"] and d["llm_by_model"][0]["model"] == "gpt-4o-mini"


def test_trends_comparison_and_unavailable(world):
    tok, vol = world["tok"], world["agents"]["Volatile Agent"]
    d = client.get(f"/api/v1/analytics/trends?range=7d&agent_id={vol}", headers=H(tok)).json()
    assert d["totals"]["executions"] == 30
    assert d["comparison"]["executions"]["available"] is True
    assert d["comparison"]["success_rate"]["current"] == 50.0
    assert d["comparison"]["success_rate"]["previous"] == 100.0
    d24 = client.get("/api/v1/analytics/trends?range=24h", headers=H(tok)).json()
    assert d24["granularity"] == "hourly"
    # fresh user: no history -> comparison explicitly unavailable with reason
    fresh = make_user("trends5")
    d2 = client.get("/api/v1/analytics/trends?range=7d", headers=H(fresh)).json()
    assert d2["comparison"]["executions"]["available"] is False
    assert "minimum" in d2["comparison"]["executions"]["reason"]
    assert client.get("/api/v1/analytics/trends?range=custom", headers=H(tok)).status_code == 422
    assert client.get("/api/v1/analytics/trends?range=bogus", headers=H(tok)).status_code == 422


# ---------------- AI explanations ----------------
def test_ai_not_configured(world):
    tok, vol = world["tok"], world["agents"]["Volatile Agent"]
    items = client.get(f"/api/v1/insights?agent_id={vol}&status=all&limit=1", headers=H(tok)).json()["items"]
    assert items
    r = client.post(f"/api/v1/insights/{items[0]['id']}/explain", headers=H(tok))
    assert r.status_code == 503 and r.json()["detail"]["code"] == "ai_not_configured"


def test_ai_redaction_and_payload_safety():
    payload = ai_module.build_explanation_payload(
        title="Failures up for agent sk-live-1234567890secret",
        summary="Contact owner@example.com or use Bearer abcdefghij.klm token=supersecretvalue",
        severity="high", kind="measured", category="failures",
        evidence={"current_failure_rate": 0.5, "error": "sk-proj-aaaaaaaaaaaaaaaaaaaa",
                  "note": "mail a@b.com", "long": "x" * 500},
        agent_name="Agent user@example.com")
    blob = json.dumps(payload)
    assert "owner@example.com" not in blob and "a@b.com" not in blob
    assert "supersecretvalue" not in blob and "sk-proj" not in blob
    assert "error" not in payload["evidence_numbers"]
    assert payload["evidence_numbers"]["current_failure_rate"] == 0.5
    assert payload["kind"] == "measured"


def test_ai_explain_fake_transport_and_outage(monkeypatch):
    monkeypatch.setattr(config_module, "AI_PROVIDER", "openai")
    monkeypatch.setattr(config_module, "AI_API_KEY", "sk-test-key")
    monkeypatch.setattr(ai_module, "AI_API_KEY", "sk-test-key")

    def ok_transport(method, url, headers, body):
        assert json.loads(body)["model"]
        return 200, {"choices": [{"message": {"content": "Failures doubled this week."}}]}

    text = ai_module.explain_finding({"evidence_numbers": {"n": 1}}, transport=ok_transport)
    assert text == "Failures doubled this week."

    def boom(method, url, headers, body):
        raise ConnectionError("down")

    with pytest.raises(ai_module.AIUnavailable):
        ai_module.explain_finding({"evidence_numbers": {"n": 1}}, transport=boom)
