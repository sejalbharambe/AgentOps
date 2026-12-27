"""Phase 4 tests: organizations/roles/invitations, usage limits, billing/Stripe webhooks, retention."""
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
from app.models import Execution, Project
from scripts.retention import run_retention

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
    tok = make_user("owner4")
    orgs = client.get("/api/v1/organizations", headers=H(tok)).json()
    personal = [o for o in orgs if o["is_personal"]][0]
    return {"tok": tok, "org": personal["id"]}


@pytest.fixture(autouse=True)
def _fresh_limiter():
    from app import ratelimit as _rl
    orig = main_module._ratelimit.limiter
    main_module._ratelimit.limiter = _rl.InMemoryLimiter()
    yield
    main_module._ratelimit.limiter = orig


# ---------------- organizations ----------------
def test_personal_org_and_free_plan_on_signup(world):
    orgs = client.get("/api/v1/organizations", headers=H(world["tok"])).json()
    assert len(orgs) == 1 and orgs[0]["is_personal"] is True and orgs[0]["role"] == "owner"
    sub = client.get("/api/v1/billing/subscription", headers=H(world["tok"])).json()
    assert sub["subscription"]["plan"] == "free" and sub["subscription"]["status"] == "active"
    assert sub["billing_configured"] is False  # no Stripe env in tests


def test_org_crud_and_project_scoping(world):
    tok = world["tok"]
    r = client.post("/api/v1/organizations", json={"name": "Acme Team"}, headers=H(tok))
    assert r.status_code == 201, r.text
    org = r.json()
    assert org["role"] == "owner" and org["is_personal"] is False
    # project created inside the org
    p = client.post("/api/v1/projects", json={"name": "Shared", "organization_id": org["id"]}, headers=H(tok)).json()
    assert p["organization_id"] == org["id"]
    # patch rename (owner), read back
    r2 = client.patch(f"/api/v1/organizations/{org['id']}", json={"name": "Acme Inc"}, headers=H(tok))
    assert r2.status_code == 200 and r2.json()["name"] == "Acme Inc"
    world["org2"] = org["id"]
    world["shared_project"] = p["id"]
    # personal org cannot be deleted
    assert client.delete(f"/api/v1/organizations/{world['org']}", headers=H(tok)).status_code == 400
    # unknown org -> 404
    assert client.get("/api/v1/organizations/00000000-0000-0000-0000-000000000000", headers=H(tok)).status_code == 404


def test_invitation_flow_and_roles(world):
    tok, org_id = world["tok"], world["org2"]
    member_tok = make_user("member4")
    # owner invites member
    r = client.post(f"/api/v1/organizations/{org_id}/invitations", json={"email": "member4@example.com", "role": "member"}, headers=H(tok))
    assert r.status_code == 201, r.text
    token = r.json()["invitation_token"]
    assert token and r.json()["status"] == "pending"
    # invite token is not stored in plaintext anywhere in the list response
    listed = client.get(f"/api/v1/organizations/{org_id}/invitations", headers=H(tok)).json()
    assert all("invitation_token" not in i for i in listed)
    # before accepting: no access
    assert client.get(f"/api/v1/organizations/{org_id}", headers=H(member_tok)).status_code == 404
    projects_before = client.get("/api/v1/projects", headers=H(member_tok)).json()
    assert all(p["id"] != world["shared_project"] for p in projects_before)
    # accept
    r2 = client.post("/api/v1/organizations/accept-invitation", json={"token": token}, headers=H(member_tok))
    assert r2.status_code == 200 and r2.json()["role"] == "member"
    # replay token -> already used (404), no duplicate membership
    assert client.post("/api/v1/organizations/accept-invitation", json={"token": token}, headers=H(member_tok)).status_code == 404
    # member now sees the shared project and org
    projects_after = client.get("/api/v1/projects", headers=H(member_tok)).json()
    assert any(p["id"] == world["shared_project"] for p in projects_after)
    assert client.get(f"/api/v1/organizations/{org_id}", headers=H(member_tok)).status_code == 200
    # member cannot invite, rename, or checkout
    assert client.post(f"/api/v1/organizations/{org_id}/invitations", json={"email": "x@example.com"}, headers=H(member_tok)).status_code == 403
    assert client.patch(f"/api/v1/organizations/{org_id}", json={"name": "hax"}, headers=H(member_tok)).status_code == 403
    assert client.post("/api/v1/billing/checkout", json={"plan": "pro", "organization_id": org_id}, headers=H(member_tok)).status_code == 403
    # member can read billing (usage visible)
    assert client.get(f"/api/v1/billing/subscription?organization_id={org_id}", headers=H(member_tok)).status_code == 200
    # owner promotes/demotes + removes
    members = client.get(f"/api/v1/organizations/{org_id}/members", headers=H(tok)).json()
    mem = [m for m in members if m["role"] == "member"][0]
    r3 = client.patch(f"/api/v1/organizations/{org_id}/members/{mem['id']}", json={"role": "admin"}, headers=H(tok))
    assert r3.status_code == 200 and r3.json()["role"] == "admin"
    # outsider still locked out
    outsider = make_user("outsider4")
    assert client.get(f"/api/v1/organizations/{org_id}", headers=H(outsider)).status_code == 404
    assert client.get(f"/api/v1/organizations/{org_id}/members", headers=H(outsider)).status_code == 404
    world["member_tok"] = member_tok


# ---------------- usage metering + limits ----------------
def _setup_keyed_project(tok):
    pid = client.post("/api/v1/projects", json={"name": "Metered"}, headers=H(tok)).json()["id"]
    key = client.post(f"/api/v1/projects/{pid}/api-keys", json={"name": "k"}, headers=H(tok)).json()["api_key"]
    return pid, {"X-API-Key": key}


def test_usage_counts_from_telemetry(world):
    tok = world["tok"]
    pid, KH = _setup_keyed_project(tok)
    for i in range(3):
        r = client.post("/api/v1/ingest/executions", json={
            "agent_name": "Metered Agent", "status": "success", "input": f"q{i}",
            "model": "gpt-4o-mini", "prompt_tokens": 10, "completion_tokens": 5}, headers=KH)
        assert r.status_code == 201, r.text
    sub = client.get("/api/v1/billing/subscription", headers=H(tok)).json()
    m = sub["usage"]["metrics"]
    assert m["executions"]["used"] >= 3
    assert m["api_requests"]["used"] >= 3
    assert m["ingest_bytes"]["used"] > 0
    assert m["tokens"]["used"] >= 45
    assert sub["usage"]["tokens_reported"] is True
    assert m["executions"]["limit"] == config_module.PLANS["free"]["executions"]


def test_limit_block_replay_and_completion_exemptions(world, monkeypatch):
    tok = make_user("limit4")  # fresh user/org => clean counters for this test
    pid, KH = _setup_keyed_project(tok)
    monkeypatch.setitem(main_module.PLANS["free"], "executions", 2)
    monkeypatch.setitem(main_module.PLANS["free"], "traces", 2)
    # two creations succeed; keep one running trace to complete later
    r1 = client.post("/api/v1/ingest/traces", json={"agent_name": "Limit Agent", "name": "t1", "status": "running",
                                                    "client_trace_id": f"lim-{RUN}-1"}, headers=KH)
    assert r1.status_code == 201, r1.text
    r2 = client.post("/api/v1/ingest/traces", json={"agent_name": "Limit Agent", "name": "t2", "status": "running",
                                                    "client_trace_id": f"lim-{RUN}-2"}, headers=KH)
    assert r2.status_code == 201, r2.text
    # already over the (lowered) limit: new creation blocked with clear 402
    r3 = client.post("/api/v1/ingest/traces", json={"agent_name": "Limit Agent", "name": "t3", "status": "running",
                                                    "client_trace_id": f"lim-{RUN}-3"}, headers=KH)
    assert r3.status_code == 402, r3.text
    detail = r3.json()["detail"]
    assert detail["code"] == "usage_limit_exceeded" and detail["plan"] == "free"
    # exact replay of an accepted trace is NOT blocked (dedupe before limits)
    replay = client.post("/api/v1/ingest/traces", json={"agent_name": "Limit Agent", "name": "t1",
                                                       "client_trace_id": f"lim-{RUN}-1"}, headers=KH)
    assert replay.status_code == 200 and replay.json().get("deduplicated") is True
    # completing already-started work still works (no discarded telemetry)
    tid = r1.json()["trace_id"]
    assert client.post(f"/api/v1/ingest/traces/{tid}/spans", json={"name": "late span"}, headers=KH).status_code == 201
    assert client.post(f"/api/v1/ingest/traces/{tid}/complete", json={"status": "success", "output": "ok"}, headers=KH).status_code == 200
    # warn policy accepts overage instead
    monkeypatch.setattr(main_module, "USAGE_LIMIT_POLICY", "warn")
    r4 = client.post("/api/v1/ingest/traces", json={"agent_name": "Limit Agent", "name": "t4"}, headers=KH)
    assert r4.status_code == 201, r4.text


# ---------------- billing / Stripe ----------------
def _configure_stripe(monkeypatch):
    monkeypatch.setattr(config_module, "STRIPE_SECRET_KEY", "sk_test_fake")
    monkeypatch.setattr(config_module, "STRIPE_WEBHOOK_SECRET", "whsec_test")
    monkeypatch.setattr(config_module, "STRIPE_PRICE_PRO", "price_pro_123")
    monkeypatch.setattr(config_module, "STRIPE_PRICE_TEAM", "price_team_123")
    monkeypatch.setattr(main_module, "STRIPE_SECRET_KEY", "sk_test_fake")
    monkeypatch.setattr(main_module, "STRIPE_WEBHOOK_SECRET", "whsec_test")
    monkeypatch.setattr(main_module, "STRIPE_PRICE_PRO", "price_pro_123")
    monkeypatch.setattr(main_module, "STRIPE_PRICE_TEAM", "price_team_123")


class FakeStripe:
    instances = []
    def __init__(self, secret, transport=None):
        FakeStripe.instances.append(self)
    def create_checkout_session(self, **kw):
        FakeStripe.last_checkout = kw
        return {"id": "cs_test_1", "url": "https://checkout.stripe.com/test"}
    def create_billing_portal_session(self, **kw):
        return {"id": "bps_1", "url": "https://billing.stripe.com/portal"}


def _sign(payload: bytes, secret="whsec_test", ts=None):
    ts = ts or int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={sig}"


def test_billing_unconfigured_is_honest(world):
    plans = client.get("/api/v1/billing/plans", headers=H(world["tok"])).json()
    assert plans["billing_configured"] is False
    assert plans["plans"]["free"]["checkout_available"] is False
    r = client.post("/api/v1/billing/checkout", json={"plan": "pro"}, headers=H(world["tok"]))
    assert r.status_code == 503 and r.json()["detail"]["code"] == "billing_not_configured"
    r2 = client.post("/api/v1/billing/portal", json={}, headers=H(world["tok"]))
    assert r2.status_code == 503


def test_checkout_does_not_activate_and_webhook_syncs(world, monkeypatch):
    _configure_stripe(monkeypatch)
    monkeypatch.setattr(main_module, "StripeClient", FakeStripe)
    tok = world["tok"]
    r = client.post("/api/v1/billing/checkout", json={"plan": "pro"}, headers=H(tok))
    assert r.status_code == 200, r.text
    assert r.json()["checkout_url"] == "https://checkout.stripe.com/test"
    assert FakeStripe.last_checkout["price_id"] == "price_pro_123"
    # redirect/session alone must NOT activate the plan
    sub = client.get("/api/v1/billing/subscription", headers=H(tok)).json()
    assert sub["subscription"]["plan"] == "free"
    # verified webhook activates
    event = {"id": f"evt_{RUN}_1", "type": "customer.subscription.created", "data": {"object": {
        "id": "sub_123", "object": "subscription", "customer": "cus_123", "status": "active",
        "current_period_start": int((NOW - timedelta(days=1)).timestamp()),
        "current_period_end": int((NOW + timedelta(days=29)).timestamp()),
        "cancel_at_period_end": False,
        "metadata": {"organization_id": world["org"]},
        "items": {"data": [{"price": {"id": "price_pro_123"}}]},
    }}}
    payload = json.dumps(event).encode()
    r2 = client.post("/api/v1/billing/webhook", content=payload,
                     headers={"Stripe-Signature": _sign(payload), "Content-Type": "application/json"})
    assert r2.status_code == 200 and r2.json()["received"] is True
    sub2 = client.get("/api/v1/billing/subscription", headers=H(tok)).json()
    assert sub2["subscription"]["plan"] == "pro" and sub2["subscription"]["status"] == "active"
    assert sub2["manage_available"] is True
    # idempotent replay
    r3 = client.post("/api/v1/billing/webhook", content=payload,
                     headers={"Stripe-Signature": _sign(payload), "Content-Type": "application/json"})
    assert r3.status_code == 200 and r3.json().get("duplicate") is True
    # bad signature rejected, state unchanged
    r4 = client.post("/api/v1/billing/webhook", content=payload,
                     headers={"Stripe-Signature": _sign(payload, secret="whsec_wrong"), "Content-Type": "application/json"})
    assert r4.status_code == 400
    # stale timestamp rejected
    r5 = client.post("/api/v1/billing/webhook", content=payload,
                     headers={"Stripe-Signature": _sign(payload, ts=int(time.time()) - 10_000), "Content-Type": "application/json"})
    assert r5.status_code == 400
    # cancellation webhook downgrades to free at sync time
    cancel = {"id": f"evt_{RUN}_2", "type": "customer.subscription.deleted", "data": {"object": {
        "id": "sub_123", "object": "subscription", "customer": "cus_123", "status": "canceled",
        "current_period_start": int((NOW - timedelta(days=1)).timestamp()),
        "current_period_end": int((NOW + timedelta(days=29)).timestamp()),
        "metadata": {"organization_id": world["org"]},
        "items": {"data": [{"price": {"id": "price_pro_123"}}]},
    }}}
    cpayload = json.dumps(cancel).encode()
    r6 = client.post("/api/v1/billing/webhook", content=cpayload,
                     headers={"Stripe-Signature": _sign(cpayload), "Content-Type": "application/json"})
    assert r6.status_code == 200
    sub3 = client.get("/api/v1/billing/subscription", headers=H(tok)).json()
    assert sub3["subscription"]["plan"] == "free" and sub3["subscription"]["status"] == "canceled"


def test_portal_requires_customer(world, monkeypatch):
    _configure_stripe(monkeypatch)
    monkeypatch.setattr(main_module, "StripeClient", FakeStripe)
    tok2 = make_user("portal4")
    r = client.post("/api/v1/billing/portal", json={}, headers=H(tok2))
    assert r.status_code == 400  # no Stripe customer yet


# ---------------- retention ----------------
def test_retention_deletes_only_old_telemetry(world):
    tok = world["tok"]
    pid, KH = _setup_keyed_project(tok)
    old_id = client.post("/api/v1/ingest/executions", json={
        "agent_name": "Old Agent", "status": "success", "input": "ancient"}, headers=KH).json()["execution_id"]
    new_id = client.post("/api/v1/ingest/executions", json={
        "agent_name": "Old Agent", "status": "success", "input": "fresh"}, headers=KH).json()["execution_id"]
    db = SessionLocal()
    old = db.query(Execution).filter(Execution.id == old_id).first()
    old.started_at = NOW - timedelta(days=45)
    db.commit()
    counts = run_retention(db, 30, now=NOW)
    assert counts["executions"] >= 1
    assert db.query(Execution).filter(Execution.id == old_id).first() is None
    assert db.query(Execution).filter(Execution.id == new_id).first() is not None
    db.close()
    with pytest.raises(ValueError):
        run_retention(SessionLocal(), 0)


def test_health_reports_version():
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["version"] == "0.4.0"
    assert r.headers.get("x-content-type-options") == "nosniff"
