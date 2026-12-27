"""Phase 1.5 security tests: auth, cross-user isolation, API keys,
ingestion hardening, rate limiting, Supabase JWT verification."""
import base64, json, os, sys, time, uuid
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_agentops.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi.testclient import TestClient
from app.main import app
from app import security, ratelimit
import app.main as main_module
from app.config import AUTH_SECRET

client = TestClient(app)
RUN = uuid.uuid4().hex[:8]


def make_user(tag):
    r = client.post("/api/v1/auth/signup", json={"email": f"{tag}-{RUN}@example.com", "password": "password-123"})
    assert r.status_code == 201, r.text
    return r.json()["access_token"]


def H(tok): return {"Authorization": f"Bearer {tok}"}


@pytest.fixture(scope="module")
def world():
    tok_a = make_user("alice")
    pid_a = client.post("/api/v1/projects", json={"name": "A project"}, headers=H(tok_a)).json()["id"]
    aid_a = client.post("/api/v1/agents", json={"project_id": pid_a, "name": "A agent"}, headers=H(tok_a)).json()["id"]
    key_a = client.post(f"/api/v1/projects/{pid_a}/api-keys", json={"name": "k"}, headers=H(tok_a)).json()["api_key"]
    eid_a = client.post("/api/v1/ingest/executions",
                        json={"agent_id": aid_a, "status": "success", "input": "secret-A-input", "output": "ok"},
                        headers={"X-API-Key": key_a}).json()["execution_id"]
    kid_a = client.get(f"/api/v1/projects/{pid_a}/api-keys", headers=H(tok_a)).json()[0]["id"]
    return {"tok_a": tok_a, "pid_a": pid_a, "aid_a": aid_a, "key_a": key_a, "eid_a": eid_a, "kid_a": kid_a}


@pytest.fixture(scope="module")
def tok_b():
    return make_user("bob")


# ---------------- authentication ----------------
def test_security_headers_present_on_api_responses():
    r = client.get("/health")
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert r.headers.get("x-frame-options") == "DENY"
    assert "referrer-policy" in r.headers


def test_anonymous_access_rejected(world):
    for path in ["/api/v1/me", "/api/v1/projects", "/api/v1/agents", "/api/v1/executions", "/api/v1/analytics/overview"]:
        assert client.get(path).status_code == 401, path


def test_malformed_and_tampered_tokens_rejected(world):
    assert client.get("/api/v1/me", headers=H("not-a-jwt")).status_code == 401
    tok = world["tok_a"]
    head, body, _sig = tok.split(".")
    assert client.get("/api/v1/me", headers=H(f"{head}.{body}.AAAA")).status_code == 401


def test_expired_and_wrong_secret_tokens_rejected(world):
    expired = security._sign_hs256({"sub": "x", "email": "x@e.com", "exp": int(time.time()) - 3600}, AUTH_SECRET)
    assert client.get("/api/v1/me", headers=H(expired)).status_code == 401
    wrong = security._sign_hs256({"sub": "x", "email": "x@e.com", "exp": int(time.time()) + 3600}, "attacker-secret-attacker-secret-12")
    assert client.get("/api/v1/me", headers=H(wrong)).status_code == 401


def test_api_key_cannot_authenticate_dashboard(world):
    assert client.get("/api/v1/me", headers=H(world["key_a"])).status_code == 401
    assert client.get("/api/v1/projects", headers={"X-API-Key": world["key_a"]}).status_code == 401


def test_user_jwt_cannot_ingest(world):
    r = client.post("/api/v1/ingest/executions", json={"agent_name": "x"}, headers=H(world["tok_a"]))
    assert r.status_code == 401


def _supabase_hs256_token(monkeypatch, **over):
    monkeypatch.setattr(security, "SUPABASE_URL", "https://proj.supabase.co")
    monkeypatch.setattr(security, "SUPABASE_JWT_SECRET", "supabase-hs256-secret-for-tests-0123456789")
    payload = {"sub": str(uuid.uuid4()), "email": "sb@example.com", "aud": "authenticated",
               "iss": "https://proj.supabase.co/auth/v1", "exp": int(time.time()) + 3600}
    payload.update(over)
    return security._sign_hs256(payload, "supabase-hs256-secret-for-tests-0123456789")


def test_supabase_hs256_valid_and_claim_validation(monkeypatch):
    good = _supabase_hs256_token(monkeypatch)
    r = client.get("/api/v1/me", headers=H(good))
    assert r.status_code == 200 and r.json()["email"] == "sb@example.com"  # identity from verified token sub
    bad_aud = _supabase_hs256_token(monkeypatch, aud="anon")
    assert client.get("/api/v1/me", headers=H(bad_aud)).status_code == 401
    bad_iss = _supabase_hs256_token(monkeypatch, iss="https://evil.example.com/auth/v1")
    assert client.get("/api/v1/me", headers=H(bad_iss)).status_code == 401
    expired = _supabase_hs256_token(monkeypatch, exp=int(time.time()) - 10)
    assert client.get("/api/v1/me", headers=H(expired)).status_code == 401


def test_supabase_jwks_rs256(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric import rsa, padding
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.backends import default_backend

    priv = rsa.generate_private_key(65537, 2048, default_backend())
    pub = priv.public_key().public_numbers()

    def b64u(n: bytes): return base64.urlsafe_b64encode(n).rstrip(b"=").decode()
    jwk = {"kid": "test-key-1", "kty": "RSA", "alg": "RS256",
           "n": b64u(pub.n.to_bytes((pub.n.bit_length() + 7) // 8, "big")),
           "e": b64u(pub.e.to_bytes((pub.e.bit_length() + 7) // 8, "big"))}
    monkeypatch.setattr(security, "SUPABASE_URL", "https://proj.supabase.co")
    monkeypatch.setattr(security, "SUPABASE_JWKS_URL", "https://proj.supabase.co/.well-known/jwks.json")
    monkeypatch.setattr(security, "_fetch_jwks", lambda: {"test-key-1": jwk})

    def sign(payload, alg="RS256", kid="test-key-1"):
        header = {"alg": alg, "typ": "JWT", "kid": kid}
        msg = b64u(json.dumps(header).encode()) + "." + b64u(json.dumps(payload).encode())
        sig = priv.sign(msg.encode(), padding.PKCS1v15(), hashes.SHA256())
        return f"{msg}.{b64u(sig)}"

    base = {"sub": str(uuid.uuid4()), "email": "jwks@example.com", "aud": "authenticated",
            "iss": "https://proj.supabase.co/auth/v1", "exp": int(time.time()) + 3600}
    r = client.get("/api/v1/me", headers=H(sign(base)))
    assert r.status_code == 200 and r.json()["email"] == "jwks@example.com"
    assert client.get("/api/v1/me", headers=H(sign({**base, "aud": "anon"}))).status_code == 401
    assert client.get("/api/v1/me", headers=H(sign(base, kid="unknown-kid"))).status_code == 401
    # alg=none must never verify
    none_tok = b64u(json.dumps({"alg": "none", "typ": "JWT"}).encode()) + "." + b64u(json.dumps(base).encode()) + "."
    assert client.get("/api/v1/me", headers=H(none_tok)).status_code == 401


def test_health_endpoint_safe(world):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["database"] == "ok"
    text = r.text.lower()
    assert "sqlite" not in text and "postgresql" not in text and "password" not in text


# ---------------- cross-user authorization ----------------
def test_cross_user_project_isolation(world, tok_b):
    pid = world["pid_a"]
    assert client.patch(f"/api/v1/projects/{pid}", json={"name": "hijacked"}, headers=H(tok_b)).status_code == 404
    assert client.delete(f"/api/v1/projects/{pid}", headers=H(tok_b)).status_code == 404
    assert client.get("/api/v1/analytics/overview?project_id=" + pid, headers=H(tok_b)).status_code == 404
    assert client.post(f"/api/v1/projects/{pid}/test-event", json={}, headers=H(tok_b)).status_code == 404


def test_cross_user_agent_isolation(world, tok_b):
    aid = world["aid_a"]
    assert client.get(f"/api/v1/agents/{aid}", headers=H(tok_b)).status_code == 404
    assert client.patch(f"/api/v1/agents/{aid}", json={"name": "hijacked"}, headers=H(tok_b)).status_code == 404
    assert client.delete(f"/api/v1/agents/{aid}", headers=H(tok_b)).status_code == 404
    assert client.get(f"/api/v1/agents?project_id={world['pid_a']}", headers=H(tok_b)).status_code == 404
    # B cannot register an agent into A's project either
    assert client.post("/api/v1/agents", json={"project_id": world["pid_a"], "name": "evil"}, headers=H(tok_b)).status_code == 404


def test_cross_user_execution_isolation(world, tok_b):
    assert client.get(f"/api/v1/executions/{world['eid_a']}", headers=H(tok_b)).status_code == 404
    r = client.get("/api/v1/executions?q=secret-A-input", headers=H(tok_b))
    assert r.json()["total"] == 0  # no leak via search


def test_cross_user_api_key_isolation(world, tok_b):
    pid, kid = world["pid_a"], world["kid_a"]
    assert client.get(f"/api/v1/projects/{pid}/api-keys", headers=H(tok_b)).status_code == 404
    assert client.post(f"/api/v1/projects/{pid}/api-keys", json={"name": "evil"}, headers=H(tok_b)).status_code == 404
    assert client.post(f"/api/v1/projects/{pid}/api-keys/{kid}/revoke", headers=H(tok_b)).status_code == 404
    assert client.post(f"/api/v1/projects/{pid}/api-keys/{kid}/rotate", headers=H(tok_b)).status_code == 404


def test_ingest_key_scoped_to_own_project(world, tok_b):
    # B creates own project+key, then tries to attach executions to A's agent via B's key
    pid_b = client.post("/api/v1/projects", json={"name": "B project"}, headers=H(tok_b)).json()["id"]
    key_b = client.post(f"/api/v1/projects/{pid_b}/api-keys", json={"name": "k"}, headers=H(tok_b)).json()["api_key"]
    r = client.post("/api/v1/ingest/executions", json={"agent_id": world["aid_a"], "input": "x"}, headers={"X-API-Key": key_b})
    assert r.status_code == 404
    # A's key used against B's execution id -> 404
    r2 = client.post(f"/api/v1/ingest/executions/{world['eid_a']}/events",
                     json={"event_type": "llm_call", "input": "x"}, headers={"X-API-Key": key_b})
    assert r2.status_code == 404


# ---------------- API key lifecycle ----------------
def test_api_key_lifecycle(world, tok_b):
    tok_a, pid_a = world["tok_a"], world["pid_a"]
    created = client.post(f"/api/v1/projects/{pid_a}/api-keys", json={"name": "lifecycle"}, headers=H(tok_a))
    assert created.status_code == 201
    plain = created.json()["api_key"]
    assert plain.startswith("ao_live_")
    # list responses never contain the plaintext key
    listed = client.get(f"/api/v1/projects/{pid_a}/api-keys", headers=H(tok_a)).text
    assert plain not in listed
    # works
    assert client.post("/api/v1/ingest/executions", json={"agent_name": "lc", "input": "x"}, headers={"X-API-Key": plain}).status_code == 201
    kid = created.json()["id"]
    # rotate: old stops immediately, new works
    rotated = client.post(f"/api/v1/projects/{pid_a}/api-keys/{kid}/rotate", headers=H(tok_a)).json()
    new_plain = rotated["api_key"]
    assert client.post("/api/v1/ingest/executions", json={"agent_name": "lc", "input": "x"}, headers={"X-API-Key": plain}).status_code == 401
    assert client.post("/api/v1/ingest/executions", json={"agent_name": "lc", "input": "x"}, headers={"X-API-Key": new_plain}).status_code == 201
    # revoke: stops immediately
    client.post(f"/api/v1/projects/{pid_a}/api-keys/{rotated['id']}/revoke", headers=H(tok_a))
    assert client.post("/api/v1/ingest/executions", json={"agent_name": "lc", "input": "x"}, headers={"X-API-Key": new_plain}).status_code == 401


# ---------------- ingestion hardening ----------------
@pytest.fixture(scope="module")
def ingest(world):
    return {"KH": {"X-API-Key": world["key_a"]}}


def test_ingest_validation(world, ingest):
    KH = ingest["KH"]
    assert client.post("/api/v1/ingest/executions", json={"agent_name": "a", "status": "bogus"}, headers=KH).status_code == 422
    assert client.post("/api/v1/ingest/executions", json={"agent_name": "a", "prompt_tokens": -1}, headers=KH).status_code == 422
    assert client.post("/api/v1/ingest/executions", json={"agent_name": "a", "duration_ms": -5}, headers=KH).status_code == 422
    assert client.post("/api/v1/ingest/executions", json={"agent_name": "a", "started_at": "not-a-date"}, headers=KH).status_code == 422
    assert client.post("/api/v1/ingest/executions", json={"agent_name": "a", "started_at": "2999-01-01T00:00:00Z"}, headers=KH).status_code == 422
    ev = client.post(f"/api/v1/ingest/executions/{world['eid_a']}/events", json={"event_type": "Bad Type!"}, headers=KH)
    assert ev.status_code == 422


def test_ingest_oversized_payload(world, ingest):
    big = {"agent_name": "a", "input": "x" * 1_100_000}
    r = client.post("/api/v1/ingest/executions", json=big, headers=ingest["KH"])
    assert r.status_code == 413


def test_ingest_idempotency_and_state_machine(world, ingest):
    KH = ingest["KH"]
    body = {"agent_name": "idem-agent", "status": "running", "input": "hi", "client_execution_id": f"idem-{RUN}"}
    r1 = client.post("/api/v1/ingest/executions", json=body, headers=KH)
    assert r1.status_code == 201
    eid = r1.json()["execution_id"]
    r2 = client.post("/api/v1/ingest/executions", json=body, headers=KH)
    assert r2.status_code == 200 and r2.json()["execution_id"] == eid  # deduplicated, no duplicate row

    ev_body = {"event_type": "llm_call", "name": "LLM", "client_event_id": f"ev-{RUN}"}
    e1 = client.post(f"/api/v1/ingest/executions/{eid}/events", json=ev_body, headers=KH)
    assert e1.status_code == 201
    e2 = client.post(f"/api/v1/ingest/executions/{eid}/events", json=ev_body, headers=KH)
    assert e2.status_code == 200 and e2.json()["id"] == e1.json()["id"]  # duplicate event deduplicated

    done = client.post(f"/api/v1/ingest/executions/{eid}/complete", json={"status": "success", "output": "ok"}, headers=KH)
    assert done.status_code == 200
    # state machine: second complete and late events are rejected
    assert client.post(f"/api/v1/ingest/executions/{eid}/complete", json={"status": "success"}, headers=KH).status_code == 409
    assert client.post(f"/api/v1/ingest/executions/{eid}/events", json={"event_type": "llm_call", "client_event_id": f"late-{RUN}"}, headers=KH).status_code == 409


# ---------------- rate limiting ----------------
def test_rate_limit_separate_counters_and_429(monkeypatch):
    monkeypatch.setattr(main_module, "RATE_LIMIT_AUTH", 3)
    monkeypatch.setattr(ratelimit, "limiter", ratelimit.InMemoryLimiter())
    # also patch the reference used by middleware (module attribute)
    monkeypatch.setattr(main_module._ratelimit, "limiter", ratelimit.limiter)
    try:
        codes = [client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"}).status_code for _ in range(4)]
        assert codes[:3] == [401, 401, 401] and codes[3] == 429
        r = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"})
        assert r.status_code == 429 and r.json()["detail"] and r.headers.get("retry-after")
        # unrelated category (api) is unaffected by the exhausted auth bucket
        assert client.get("/api/v1/projects").status_code == 401  # not 429
    finally:
        main_module._ratelimit.limiter = ratelimit.InMemoryLimiter()


def test_redis_limiter_shared_across_instances():
    import fakeredis
    fake = fakeredis.FakeRedis()
    a = ratelimit.RedisLimiter(fake)
    b = ratelimit.RedisLimiter(fake)  # second "instance" sharing Redis
    for _ in range(3):
        assert a.check("ingest:key:shared", 3)[0] is True
    assert b.check("ingest:key:shared", 3)[0] is False  # shared counter sees A's usage
    assert b.check("auth:ip:1.2.3.4", 3)[0] is True     # separate category unaffected
