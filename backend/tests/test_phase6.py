"""Phase 6 launch-verification tests: cross-user/org isolation on intelligence
endpoints, API-key hygiene, webhook edge cases, production config guards,
and organization role enforcement on destructive actions."""
import hashlib, hmac, json, os, sys, time, uuid
from datetime import datetime, timedelta, timezone
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_agentops.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi.testclient import TestClient
from app.main import app
import app.main as main_module
import app.config as config_module
from app.database import SessionLocal
from app.models import AnomalyRecord, InsightRecord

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
    tok = make_user("owner6")
    pid = client.post("/api/v1/projects", json={"name": "Sec Project"}, headers=H(tok)).json()["id"]
    agent = client.post("/api/v1/agents", json={"name": "Sec Agent", "project_id": pid}, headers=H(tok)).json()["id"]
    db = SessionLocal()
    db.add(AnomalyRecord(project_id=pid, agent_id=agent, detector="failure_rate", severity="high",
                         title="Seeded anomaly", explanation="seeded", metrics_json="{}",
                         window_start=NOW - timedelta(days=7), window_end=NOW,
                         dedupe_key=f"test6-anomaly-{RUN}", status="open"))
    db.add(InsightRecord(project_id=pid, agent_id=agent, category="failures", severity="high", kind="measured",
                         title="Seeded insight", summary="seeded", evidence_json="{}",
                         dedupe_key=f"test6-insight-{RUN}", status="open"))
    db.commit()
    anomaly = db.query(AnomalyRecord).filter(AnomalyRecord.dedupe_key == f"test6-anomaly-{RUN}").first()
    insight = db.query(InsightRecord).filter(InsightRecord.dedupe_key == f"test6-insight-{RUN}").first()
    db.close()
    key_resp = client.post(f"/api/v1/projects/{pid}/api-keys", json={"name": "k1"}, headers=H(tok)).json()
    return {"tok": tok, "pid": pid, "agent": agent, "anomaly": anomaly.id, "insight": insight.id,
            "full_key": key_resp["api_key"]}


@pytest.fixture(autouse=True)
def _fresh_limiter():
    from app import ratelimit as _rl
    orig = main_module._ratelimit.limiter
    main_module._ratelimit.limiter = _rl.InMemoryLimiter()
    yield
    main_module._ratelimit.limiter = orig


def test_intelligence_endpoints_isolated(world):
    outsider = make_user("outsider6")
    a = world["agent"]
    # agent-scoped endpoints: outsider gets 404 (existence not leaked)
    assert client.get(f"/api/v1/agents/{a}/health", headers=H(outsider)).status_code == 404
    assert client.get(f"/api/v1/analytics/cost-intelligence?agent_id={a}", headers=H(outsider)).status_code == 404
    assert client.get(f"/api/v1/analytics/performance-intelligence?agent_id={a}", headers=H(outsider)).status_code == 404
    assert client.get(f"/api/v1/analytics/trends?range=7d&agent_id={a}", headers=H(outsider)).status_code == 404
    assert client.get(f"/api/v1/insights?agent_id={a}", headers=H(outsider)).status_code == 404
    assert client.get(f"/api/v1/anomalies?agent_id={a}", headers=H(outsider)).status_code == 404
    assert client.post("/api/v1/intelligence/evaluate", json={"agent_id": a}, headers=H(outsider)).status_code == 404
    # record-scoped endpoints
    assert client.get(f"/api/v1/anomalies/{world['anomaly']}", headers=H(outsider)).status_code == 404
    assert client.post(f"/api/v1/anomalies/{world['anomaly']}/dismiss", headers=H(outsider)).status_code == 404
    assert client.get(f"/api/v1/insights/{world['insight']}", headers=H(outsider)).status_code == 404
    assert client.post(f"/api/v1/insights/{world['insight']}/dismiss", headers=H(outsider)).status_code == 404
    assert client.post(f"/api/v1/insights/{world['insight']}/explain", headers=H(outsider)).status_code == 404
    # unscoped lists leak nothing
    assert client.get("/api/v1/insights?status=all", headers=H(outsider)).json()["total"] == 0
    assert client.get("/api/v1/anomalies?status=all", headers=H(outsider)).json()["total"] == 0
    health = client.get("/api/v1/analytics/health", headers=H(outsider)).json()
    assert all(x["agent_id"] != a for x in health["agents"])
    # owner still sees the seeded records (sanity: fixtures are real)
    assert client.get(f"/api/v1/anomalies/{world['anomaly']}", headers=H(world["tok"])).status_code == 200
    assert client.get(f"/api/v1/insights/{world['insight']}", headers=H(world["tok"])).status_code == 200


def test_api_key_never_listed_in_full(world):
    tok = world["tok"]
    lst = client.get(f"/api/v1/projects/{world['pid']}/api-keys", headers=H(tok))
    assert lst.status_code == 200
    assert world["full_key"] not in lst.text
    items = lst.json()
    assert items and all(i.get("key_prefix") for i in items)
    assert all("api_key" not in i and "key_hash" not in i for i in items)


def test_org_delete_owner_only(world):
    tok = world["tok"]
    org = client.post("/api/v1/organizations", json={"name": "DeleteGuard"}, headers=H(tok)).json()
    member_tok = make_user("member6")
    inv = client.post(f"/api/v1/organizations/{org['id']}/invitations",
                      json={"email": "m6@example.com", "role": "member"}, headers=H(tok)).json()
    r = client.post("/api/v1/organizations/accept-invitation", json={"token": inv["invitation_token"]}, headers=H(member_tok))
    assert r.status_code == 200
    # member cannot delete the org, rename it, or invite
    assert client.delete(f"/api/v1/organizations/{org['id']}", headers=H(member_tok)).status_code == 403
    # promote to admin: still cannot delete (owner-only)
    members = client.get(f"/api/v1/organizations/{org['id']}/members", headers=H(tok)).json()
    mem = [m for m in members if m["role"] == "member"][0]
    assert client.patch(f"/api/v1/organizations/{org['id']}/members/{mem['id']}", json={"role": "admin"}, headers=H(tok)).status_code == 200
    assert client.delete(f"/api/v1/organizations/{org['id']}", headers=H(member_tok)).status_code == 403
    # owner can delete (FK-safe teardown)
    assert client.delete(f"/api/v1/organizations/{org['id']}", headers=H(tok)).status_code == 200


def _sign(payload: bytes, secret="whsec_test"):
    ts = int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={sig}"


def test_webhook_edge_cases(world, monkeypatch):
    monkeypatch.setattr(config_module, "STRIPE_WEBHOOK_SECRET", "whsec_test")
    monkeypatch.setattr(main_module, "STRIPE_WEBHOOK_SECRET", "whsec_test")
    payload = json.dumps({"id": f"evt6_{RUN}", "type": "invoice.payment_failed", "data": {"object": {"subscription": "sub_nope"}}}).encode()
    # missing signature header
    assert client.post("/api/v1/billing/webhook", content=payload, headers={"Content-Type": "application/json"}).status_code == 400
    # garbage signature
    assert client.post("/api/v1/billing/webhook", content=payload,
                       headers={"Stripe-Signature": "t=1,v1=deadbeef", "Content-Type": "application/json"}).status_code == 400
    # valid signature over malformed JSON -> 400 invalid payload (not 500)
    bad = b"{not json"
    r = client.post("/api/v1/billing/webhook", content=bad,
                    headers={"Stripe-Signature": _sign(bad), "Content-Type": "application/json"})
    assert r.status_code == 400
    # valid event for unknown subscription is accepted + idempotent
    r2 = client.post("/api/v1/billing/webhook", content=payload,
                     headers={"Stripe-Signature": _sign(payload), "Content-Type": "application/json"})
    assert r2.status_code == 200 and r2.json()["received"] is True
    r3 = client.post("/api/v1/billing/webhook", content=payload,
                     headers={"Stripe-Signature": _sign(payload), "Content-Type": "application/json"})
    assert r3.status_code == 200 and r3.json().get("duplicate") is True


def test_production_config_guards(monkeypatch):
    monkeypatch.setattr(config_module, "IS_PRODUCTION", True)
    monkeypatch.setattr(config_module, "FRONTEND_ORIGINS", ["*"])
    problems = config_module.validate_config()
    assert any("wildcard" in p for p in problems)
    # explicit origins pass the CORS check
    monkeypatch.setattr(config_module, "FRONTEND_ORIGINS", ["https://app.example.com"])
    problems2 = config_module.validate_config()
    assert not any("FRONTEND_ORIGINS" in p for p in problems2)
