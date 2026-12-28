import json, time, re, hashlib, logging, uuid, sys, traceback
from datetime import datetime, timezone, timedelta
from typing import Optional, Any
from fastapi import FastAPI, Depends, HTTPException, Request, Header, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text as sa_text
from sqlalchemy.orm import Session
from sqlalchemy import desc, or_, func, case, and_
from sqlalchemy.sql.functions import coalesce

from .config import (
    FRONTEND_ORIGINS, SUPABASE_URL, ENVIRONMENT, IS_PRODUCTION, ALLOW_LOCAL_AUTH,
    RATE_LIMIT_AUTH, RATE_LIMIT_INGEST, RATE_LIMIT_API, TRUST_PROXY_HEADERS,
    SENTRY_DSN, assert_valid_config, supabase_configured,
    AGENT_ACTIVE_MINUTES, AGENT_IDLE_MINUTES, ALERT_EVALUATION_INTERVAL_SECONDS,
    PLANS, PLAN_NAMES, USAGE_LIMIT_POLICY, USAGE_GRACE_PERCENT,
    STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET, STRIPE_PRICE_PRO, STRIPE_PRICE_TEAM,
    STRIPE_SUCCESS_URL, STRIPE_CANCEL_URL, STRIPE_PORTAL_RETURN_URL,
    stripe_configured, stripe_price_for, DATA_RETENTION_DAYS,
)
from .database import engine, Base, get_db, SessionLocal, ensure_added_columns
from .models import (
    Profile, Project, Agent, ApiKey, Execution, ExecutionEvent,
    Trace, Span, AlertRule, Alert, NotificationPreference,
    Organization, OrganizationMember, OrganizationInvitation, Subscription,
    StripeEvent, ApiRequestCounter,
    AnomalyRecord, InsightRecord, HealthSnapshot,
)
from .security import (
    hash_password, verify_password, create_user_token, verify_user_token,
    generate_api_key, hash_api_key, api_key_matches,
)
from .pricing import estimate_cost, known_models
from . import ratelimit as _ratelimit

# --- configuration guard rails (fail fast in production) ---
assert_valid_config()

# --- structured logging: NEVER log headers, bodies, tokens or keys ---
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')
log = logging.getLogger("agentops")
if SENTRY_DSN:  # optional error-reporting hook; no-op when not configured/installed
    try:
        import sentry_sdk  # type: ignore
        sentry_sdk.init(dsn=SENTRY_DSN, environment=ENVIRONMENT, traces_sample_rate=0.0)
        log.info("error reporting enabled via SENTRY_DSN")
    except Exception:
        log.warning("SENTRY_DSN set but sentry-sdk unavailable; continuing without it")

Base.metadata.create_all(bind=engine)
ensure_added_columns()

def _backfill_traces():
    """One trace per pre-existing execution (idempotent; additive migration for SQLite dev DBs)."""
    db = SessionLocal()
    try:
        agent_names = {a.id: a.name for a in db.query(Agent).all()}
        have = {t.execution_id for t in db.query(Trace).all() if t.execution_id}
        for e in db.query(Execution).all():
            if e.id not in have:
                db.add(Trace(project_id=e.project_id, agent_id=e.agent_id, execution_id=e.id,
                             name=agent_names.get(e.agent_id or "", "Execution"), status=e.status,
                             started_at=e.started_at, completed_at=e.completed_at, duration_ms=e.duration_ms))
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()

_backfill_traces()

# ---------- Phase 4: organizations (helpers; backfill runs at startup) ----------
def _ensure_subscription(db: Session, org: Organization) -> Subscription:
    sub = db.query(Subscription).filter(Subscription.organization_id == org.id).first()
    if not sub:
        sub = Subscription(organization_id=org.id, plan="free", status="active")
        db.add(sub); db.flush()
    return sub

def _personal_org(db: Session, user: Profile) -> Organization:
    """The user's personal organization, created on demand (idempotent).
    Every user always has exactly one; projects default into it."""
    m = (db.query(OrganizationMember)
         .join(Organization, Organization.id == OrganizationMember.organization_id)
         .filter(OrganizationMember.profile_id == user.id, Organization.is_personal.is_(True))
         .first())
    if m:
        org = db.query(Organization).filter(Organization.id == m.organization_id).first()
        _ensure_subscription(db, org)
        return org
    org = Organization(name=f"{user.display_name or user.email}'s organization", is_personal=True)
    db.add(org); db.flush()
    db.add(OrganizationMember(organization_id=org.id, profile_id=user.id, role="owner"))
    _ensure_subscription(db, org)
    db.flush()
    return org

def _backfill_personal_orgs():
    """Migration for existing users/projects (SQLite dev DBs): personal org
    per profile, owner membership, projects reassigned, Free subscription."""
    db = SessionLocal()
    try:
        for u in db.query(Profile).all():
            org = _personal_org(db, u)
            db.query(Project).filter(Project.user_id == u.id, Project.organization_id.is_(None))\
                .update({Project.organization_id: org.id}, synchronize_session=False)
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()

_backfill_personal_orgs()

def org_role(db: Session, user: Profile, org_id: str):
    m = db.query(OrganizationMember).filter(
        OrganizationMember.organization_id == org_id, OrganizationMember.profile_id == user.id).first()
    return m.role if m else None

def require_org(db: Session, user: Profile, org_id: str, min_role: str = "member"):
    """404 (not 403) for non-members — never reveal other orgs' existence."""
    org = db.query(Organization).filter(Organization.id == org_id).first()
    role = org_role(db, user, org_id) if org else None
    if not org or not role:
        raise HTTPException(404, "Organization not found.")
    rank = {"member": 1, "admin": 2, "owner": 3}
    if rank.get(role, 0) < rank.get(min_role, 1):
        raise HTTPException(403, f"This action requires the {min_role} role in this organization.")
    return org, role

def user_org_ids(db: Session, user: Profile):
    return [m.organization_id for m in db.query(OrganizationMember).filter(OrganizationMember.profile_id == user.id).all()]

def org_project_ids(db: Session, org_id: str):
    return [p.id for p in db.query(Project).filter(Project.organization_id == org_id).all()]

def project_org(db: Session, project: Project):
    """Owning organization of a project (falls back to creator's personal org)."""
    if project.organization_id:
        org = db.query(Organization).filter(Organization.id == project.organization_id).first()
        if org:
            return org
    owner = db.query(Profile).filter(Profile.id == project.user_id).first()
    return _personal_org(db, owner) if owner else None
app = FastAPI(title="AgentOps API", version="1.0.0", description="AI agent observability — ingestion, executions, analytics.")
log.info("startup environment=%s db_dialect=%s supabase=%s local_auth=%s rate_limiter=%s",
         ENVIRONMENT, engine.dialect.name, supabase_configured(), ALLOW_LOCAL_AUTH,
         type(_ratelimit.limiter).__name__)

# ---------- middleware: CORS, body-size limit, category rate limit, request id ----------
app.add_middleware(CORSMiddleware, allow_origins=FRONTEND_ORIGINS, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

def _client_ip(request: Request) -> str:
    if TRUST_PROXY_HEADERS:
        xff = request.headers.get("x-forwarded-for", "")
        if xff: return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"

def _rate_identity(request: Request, category: str) -> str:
    if category == "ingest":
        raw = request.headers.get("x-api-key") or ""
        auth = request.headers.get("authorization") or ""
        if auth.lower().startswith("bearer "): raw = auth.split(" ", 1)[1].strip()
        if raw: return "key:" + hashlib.sha256(raw.encode()).hexdigest()[:32]
        return "ip:" + _client_ip(request)
    if category == "api":
        auth = request.headers.get("authorization") or ""
        if auth.lower().startswith("bearer "):
            tok = auth.split(" ", 1)[1].strip()
            if tok and not tok.startswith("ao_live_"):
                return "tok:" + hashlib.sha256(tok.encode()).hexdigest()[:32]
        return "ip:" + _client_ip(request)
    return "ip:" + _client_ip(request)  # auth category

# Defense-in-depth response headers on every API response (the Next.js
# frontend sets the same set for pages; the API must not rely on the proxy).
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

@app.middleware("http")
async def guard(request: Request, call_next):
    started = time.time()
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
    path = request.url.path
    limit_bytes = 1_048_576 if "/ingest/" in path else 262_144
    # Enforce body size by actually counting bytes (Content-Length can be
    # absent/chunked/spoofed). The body is cached for downstream handlers.
    if request.method in ("POST", "PATCH", "PUT"):
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > limit_bytes:
                return JSONResponse({"detail": "Request body too large.", "request_id": request_id}, status_code=413, headers={"X-Request-ID": request_id, **_SECURITY_HEADERS})
        async def _receive(body=body):
            return {"type": "http.request", "body": body, "more_body": False}
        request.scope["receive"] = _receive  # shared scope: downstream Request instances read from it
        request._body = body  # noqa: SLF001 - starlette body cache for this instance
    if "/ingest/" in path: category, limit = "ingest", RATE_LIMIT_INGEST
    elif "/auth/" in path: category, limit = "auth", RATE_LIMIT_AUTH
    else: category, limit = "api", RATE_LIMIT_API
    allowed, remaining, retry_after = _ratelimit.limiter.check(f"{category}:{_rate_identity(request, category)}", limit)
    rl_headers = {"X-Request-ID": request_id, "X-RateLimit-Limit": str(limit), "X-RateLimit-Remaining": str(remaining), **_SECURITY_HEADERS}
    if not allowed:
        return JSONResponse(
            {"detail": "Rate limit exceeded. Please retry shortly.", "request_id": request_id},
            status_code=429, headers={**rl_headers, "Retry-After": str(retry_after)})
    response = await call_next(request)
    for k, v in rl_headers.items(): response.headers[k] = v
    log.info("request_id=%s method=%s path=%s status=%s duration_ms=%d", request_id, request.method, path, response.status_code, int((time.time() - started) * 1000))
    return response

@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    # Log details server-side only; never leak internals to clients or log headers/bodies/tokens.
    request_id = getattr(request.state, "request_id", None)
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    log.error(
        "unhandled error request_id=%s path=%s exc_type=%s exc=%s",
        request_id,
        request.url.path,
        type(exc).__name__,
        exc,
    )
    print(f"--- TRACEBACK request_id={request_id} path={request.url.path} ---\n{tb}--- END TRACEBACK ---", file=sys.stderr, flush=True)
    return JSONResponse({"detail": "Internal server error.", "request_id": request_id}, status_code=500)

# ---------- helpers ----------
def to_text(v: Any):
    if v is None: return None
    if isinstance(v, str): return v
    try: return json.dumps(v, ensure_ascii=False)[:20000]
    except Exception: return str(v)[:20000]

def iso(dt):
    if dt is None: return None
    if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()

def parse_dt(s):
    if not s: return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        d = d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception: raise HTTPException(422, "Invalid timestamp format. Use ISO-8601.")
    now = datetime.now(timezone.utc)
    if d > now + timedelta(days=1) or d < datetime(2000, 1, 1, tzinfo=timezone.utc):
        raise HTTPException(422, "Timestamp out of plausible range.")
    return d

def exec_out(e: Execution):
    return {"id": e.id, "project_id": e.project_id, "agent_id": e.agent_id,
            "status": e.status, "input": e.input, "output": e.output, "model": e.model,
            "prompt_tokens": e.prompt_tokens, "completion_tokens": e.completion_tokens,
            "total_tokens": (e.prompt_tokens or 0) + (e.completion_tokens or 0) if (e.prompt_tokens is not None or e.completion_tokens is not None) else None,
            "estimated_cost": e.estimated_cost, "error": e.error, "source": e.source,
            "metadata": json.loads(e.metadata_json) if e.metadata_json else None,
            "started_at": iso(e.started_at), "completed_at": iso(e.completed_at), "duration_ms": e.duration_ms}

def event_out(ev: ExecutionEvent):
    return {"id": ev.id, "execution_id": ev.execution_id, "event_type": ev.event_type, "name": ev.name,
            "input": ev.input, "output": ev.output, "metadata": json.loads(ev.metadata_json) if ev.metadata_json else None,
            "timestamp": iso(ev.timestamp), "duration_ms": ev.duration_ms, "status": ev.status}

def agent_status(a: Agent):
    """Derived purely from telemetry recency (never from registration alone).
    Thresholds are configurable: AGENT_ACTIVE_MINUTES / AGENT_IDLE_MINUTES."""
    if not a.last_seen_at: return "inactive"
    ls = a.last_seen_at if a.last_seen_at.tzinfo else a.last_seen_at.replace(tzinfo=timezone.utc)
    age_min = (datetime.now(timezone.utc) - ls).total_seconds() / 60
    if age_min < AGENT_ACTIVE_MINUTES: return "active"
    if age_min < AGENT_IDLE_MINUTES: return "idle"
    return "inactive"

def agent_stats(db, agent_id, date_from=None, date_to=None):
    """Real aggregates for one agent. Token/cost are None when no priced usage reported."""
    q = db.query(Execution).filter(Execution.agent_id == agent_id)
    if date_from: q = q.filter(Execution.started_at >= date_from)
    if date_to: q = q.filter(Execution.started_at <= date_to)
    rows = q.all()
    total = len(rows)
    success = sum(1 for r in rows if r.status == "success")
    failed = sum(1 for r in rows if r.status == "failed")
    durations = [r.duration_ms for r in rows if r.duration_ms is not None]
    token_rows = [r for r in rows if r.prompt_tokens is not None or r.completion_tokens is not None]
    costs = [r.estimated_cost for r in rows if r.estimated_cost is not None]
    return {
        "executions": total, "successful_executions": success, "failed_executions": failed,
        "success_rate": round(success / total * 100, 1) if total else None,
        "failure_rate": round(failed / total * 100, 1) if total else None,
        "avg_duration_ms": round(sum(durations) / len(durations)) if durations else None,
        "prompt_tokens": sum(r.prompt_tokens or 0 for r in token_rows) if token_rows else None,
        "completion_tokens": sum(r.completion_tokens or 0 for r in token_rows) if token_rows else None,
        "total_tokens": sum((r.prompt_tokens or 0) + (r.completion_tokens or 0) for r in token_rows) if token_rows else None,
        "estimated_cost": round(sum(costs), 6) if costs else None,
    }

def agent_out(db, a: Agent):
    total = db.query(Execution).filter(Execution.agent_id == a.id).count()
    latest = db.query(Execution).filter(Execution.agent_id == a.id).order_by(desc(Execution.started_at)).first()
    stats = agent_stats(db, a.id)
    return {"id": a.id, "project_id": a.project_id, "name": a.name, "description": a.description or "",
            "framework": a.framework or "custom", "integration_type": a.integration_type or "custom",
            "created_at": iso(a.created_at), "last_seen_at": iso(a.last_seen_at),
            "status": agent_status(a), "execution_count": total,
            "successful_executions": stats["successful_executions"], "failed_executions": stats["failed_executions"],
            "success_rate": stats["success_rate"], "avg_duration_ms": stats["avg_duration_ms"],
            "total_tokens": stats["total_tokens"], "estimated_cost": stats["estimated_cost"],
            "latest_execution": exec_out(latest) if latest else None}

def agents_out(db, agents):
    """Batched agent_out for lists: grouped SQL aggregates + one latest-per-agent
    join instead of per-agent count/stats/latest queries (Phase 6 N+1 fix).
    Output shapes and semantics match agent_out exactly."""
    agents = list(agents)
    if not agents: return []
    ids = [a.id for a in agents]
    agg = {}
    rows = (db.query(Execution.agent_id,
                     func.count(Execution.id),
                     func.sum(case((Execution.status == "success", 1), else_=0)),
                     func.sum(case((Execution.status == "failed", 1), else_=0)),
                     func.avg(Execution.duration_ms),
                     func.sum(case((or_(Execution.prompt_tokens.isnot(None), Execution.completion_tokens.isnot(None)),
                                    coalesce(Execution.prompt_tokens, 0) + coalesce(Execution.completion_tokens, 0)), else_=0)),
                     func.sum(Execution.estimated_cost))
            .filter(Execution.agent_id.in_(ids)).group_by(Execution.agent_id).all())
    for aid, total, succ, failed, avg_dur, toks, cost in rows:
        agg[aid] = {"total": total or 0, "success": int(succ or 0), "failed": int(failed or 0),
                    "avg_duration_ms": round(avg_dur) if avg_dur is not None else None,
                    "total_tokens": int(toks) if toks else None,
                    "estimated_cost": round(cost, 6) if cost is not None else None}
    subq = (db.query(Execution.agent_id, func.max(Execution.started_at).label("mx"))
            .filter(Execution.agent_id.in_(ids)).group_by(Execution.agent_id).subquery())
    latest_by_agent = {}
    for e in (db.query(Execution)
              .join(subq, and_(Execution.agent_id == subq.c.agent_id, Execution.started_at == subq.c.mx)).all()):
        latest_by_agent.setdefault(e.agent_id, e)
    out = []
    for a in agents:
        s = agg.get(a.id, {"total": 0, "success": 0, "failed": 0, "avg_duration_ms": None, "total_tokens": None, "estimated_cost": None})
        latest = latest_by_agent.get(a.id)
        out.append({"id": a.id, "project_id": a.project_id, "name": a.name, "description": a.description or "",
                    "framework": a.framework or "custom", "integration_type": a.integration_type or "custom",
                    "created_at": iso(a.created_at), "last_seen_at": iso(a.last_seen_at),
                    "status": agent_status(a), "execution_count": s["total"],
                    "successful_executions": s["success"], "failed_executions": s["failed"],
                    "success_rate": round(s["success"] / s["total"] * 100, 1) if s["total"] else None,
                    "avg_duration_ms": s["avg_duration_ms"],
                    "total_tokens": s["total_tokens"], "estimated_cost": s["estimated_cost"],
                    "latest_execution": exec_out(latest) if latest else None})
    return out

def require_project(db: Session, user: Profile, project_id: str) -> Project:
    p = db.query(Project).filter(Project.id == project_id).first()
    if not p: raise HTTPException(404, "Project not found.")
    if p.user_id == user.id:
        return p
    # Phase 4: organization members can access org-scoped projects.
    if p.organization_id and org_role(db, user, p.organization_id):
        return p
    raise HTTPException(404, "Project not found.")

# ---------- Phase 4: usage metering + plan limits ----------
def _aware(dt):
    return dt if dt and dt.tzinfo else (dt.replace(tzinfo=timezone.utc) if dt else None)

def billing_period(db: Session, org: Organization):
    """Current usage period: the subscription's paid period when set by
    Stripe webhooks, else the current UTC calendar month."""
    sub = _ensure_subscription(db, org)
    start, end = _aware(sub.current_period_start), _aware(sub.current_period_end)
    if start and end and start < end:
        return start, end, sub
    now = datetime.now(timezone.utc)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start + timedelta(days=32)).replace(day=1)
    return start, end, sub

def org_project_ids_all(db: Session, org: Organization):
    """Org projects plus legacy unassigned projects of org members
    (pre-Phase-4 rows before backfill)."""
    ids = org_project_ids(db, org.id)
    member_ids = [m.profile_id for m in db.query(OrganizationMember).filter(OrganizationMember.organization_id == org.id).all()]
    if member_ids:
        ids += [p.id for p in db.query(Project).filter(
            Project.organization_id.is_(None), Project.user_id.in_(member_ids)).all()]
    return list(dict.fromkeys(ids))

def org_usage(db: Session, org: Organization):
    """Usage from actual stored telemetry in the current billing period.
    ingest_bytes = accepted create-payload bytes recorded on executions;
    api_requests = authenticated ingestion requests counted per project/day."""
    start, end, sub = billing_period(db, org)
    pids = org_project_ids_all(db, org)
    def in_period(col):
        return col >= start, col < end
    executions_q = db.query(Execution).filter(Execution.project_id.in_(pids), *in_period(Execution.started_at)) if pids else None
    if not pids:
        return {"executions": 0, "traces": 0, "spans": 0, "tokens": 0, "tokens_reported": False,
                "ingest_bytes": 0, "api_requests": 0, "period_start": start, "period_end": end, "subscription": sub}
    executions = executions_q.count()
    traces = db.query(Trace).filter(Trace.project_id.in_(pids), *in_period(Trace.started_at)).count()
    spans = db.query(Span).filter(Span.project_id.in_(pids), *in_period(Span.started_at)).count()
    token_rows = db.query(Execution.prompt_tokens, Execution.completion_tokens).filter(
        Execution.project_id.in_(pids), *in_period(Execution.started_at)).all()
    tokens = sum((p or 0) + (c or 0) for p, c in token_rows)
    tokens_reported = any(p is not None or c is not None for p, c in token_rows)
    ingest_bytes = db.query(Execution.ingest_bytes).filter(
        Execution.project_id.in_(pids), *in_period(Execution.started_at)).all()
    ingest_bytes_total = sum((r[0] or 0) for r in ingest_bytes)
    day0, day1 = start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")
    api_requests = sum(r[0] or 0 for r in db.query(ApiRequestCounter.count).filter(
        ApiRequestCounter.project_id.in_(pids),
        ApiRequestCounter.day >= day0, ApiRequestCounter.day < day1).all())
    return {"executions": executions, "traces": traces, "spans": spans, "tokens": tokens,
            "tokens_reported": tokens_reported, "ingest_bytes": ingest_bytes_total,
            "api_requests": api_requests, "period_start": start, "period_end": end, "subscription": sub}

def plan_limits(plan: str):
    base = PLANS.get(plan) or PLANS["free"]
    if USAGE_GRACE_PERCENT:
        return {k: int(v * (1 + USAGE_GRACE_PERCENT / 100)) for k, v in base.items()}
    return dict(base)

def _count_api_request(db: Session, project_id: str):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    row = db.query(ApiRequestCounter).filter(
        ApiRequestCounter.project_id == project_id, ApiRequestCounter.day == today).first()
    if row:
        row.count = (row.count or 0) + 1
        row.updated_at = datetime.now(timezone.utc)
    else:
        db.add(ApiRequestCounter(project_id=project_id, day=today, count=1))
    db.flush()

def enforce_creation_limits(db: Session, project: Project, new_bytes: int = 0, new_tokens: int = 0, new_executions: int = 1):
    """Block new trace/execution creation past plan limits (policy=block).
    Never called for spans/completions/replays: in-flight telemetry and
    exact retries are always accepted so nothing half-recorded is discarded
    and retries never double-count. With policy=warn, returns usage info
    instead of raising."""
    org = project_org(db, project)
    if not org:
        return None
    usage = org_usage(db, org)
    sub = usage["subscription"]
    limits = plan_limits(sub.plan)
    checks = [
        ("executions", usage["executions"] + new_executions, new_executions),
        ("traces", usage["traces"] + new_executions, new_executions),
        ("api_requests", usage["api_requests"] + 1, 1),
        ("ingest_bytes", usage["ingest_bytes"] + max(0, new_bytes), max(0, new_bytes)),
        ("tokens", usage["tokens"] + max(0, new_tokens), max(0, new_tokens)),
    ]
    for metric, projected, added in checks:
        limit = limits.get(metric)
        if limit is not None and projected > limit:
            if USAGE_LIMIT_POLICY == "block":
                raise HTTPException(402, {
                    "code": "usage_limit_exceeded", "metric": metric, "plan": sub.plan,
                    "limit": limit, "used": projected - added,
                    "projected": projected, "policy": USAGE_LIMIT_POLICY,
                    "message": f"{metric} usage for the {sub.plan} plan is at its limit ({limit}). "
                               "New traces/executions are paused until the next period or a plan upgrade; "
                               "already-started traces can still complete.",
                })
    return {"org": org, "subscription": sub, "usage": usage, "limits": limits}

def user_project_ids(db: Session, user: Profile):
    """Projects the user can access: ones they created, plus every project
    in an organization they belong to (Phase 4 team support)."""
    org_ids = user_org_ids(db, user)
    q = db.query(Project).filter(Project.user_id == user.id)
    rows = q.all()
    ids = [p.id for p in rows]
    if org_ids:
        ids += [p.id for p in db.query(Project).filter(Project.organization_id.in_(org_ids)).all()]
    return list(dict.fromkeys(ids))

def get_current_user(request: Request, authorization: Optional[str] = Header(None), db: Session = Depends(get_db)) -> Profile:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Authentication required.")
    token = authorization.split(" ", 1)[1].strip()
    payload = verify_user_token(token)
    if not payload: raise HTTPException(401, "Invalid or expired session. Please log in again.")
    sub = payload.get("sub"); email = payload.get("email", "")
    user = db.query(Profile).filter(Profile.id == sub).first() if sub else None
    if not user and email:
        user = db.query(Profile).filter(Profile.email == email).first()
    if not user:
        # Supabase user signing in for the first time: provision a profile row + personal org.
        if not sub: raise HTTPException(401, "Invalid session.")
        user = Profile(id=sub, email=email or f"{sub}@supabase.local")
        db.add(user); db.flush()
        _personal_org(db, user)
        db.commit(); db.refresh(user)
    return user

def get_ingest_auth(request: Request, db: Session):
    """Resolve ingestion API key -> (ApiKey, Project). Keys are ao_live_..."""
    raw = request.headers.get("x-api-key") or ""
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "): raw = auth.split(" ", 1)[1].strip()
    if not raw: raise HTTPException(401, "Missing ingestion API key. Send X-API-Key or Authorization: Bearer <key>.")
    if not raw.startswith("ao_live_"):
        raise HTTPException(401, "Invalid API key. Dashboard session tokens cannot be used for ingestion.")
    key = db.query(ApiKey).filter(ApiKey.key_hash == hash_api_key(raw)).first()
    if not key or not api_key_matches(raw, key.key_hash) or key.revoked_at:
        raise HTTPException(401, "Invalid or revoked API key.")
    key.last_used_at = datetime.now(timezone.utc); db.commit()
    project = db.query(Project).filter(Project.id == key.project_id).first()
    if not project: raise HTTPException(401, "Invalid API key.")
    # Phase 4 usage metering: count authenticated ingestion requests
    # (definition documented in docs/INTEGRATIONS.md + org_usage).
    _count_api_request(db, project.id); db.commit()
    return key, project

def resolve_agent(db, project: Project, agent_id=None, agent_name=None, framework=None):
    agent = None
    if agent_id:
        agent = db.query(Agent).filter(Agent.id == agent_id, Agent.project_id == project.id).first()
        if not agent: raise HTTPException(404, "Agent not found in this project.")
    elif agent_name:
        agent = db.query(Agent).filter(Agent.name == agent_name, Agent.project_id == project.id).first()
        if not agent:
            agent = Agent(project_id=project.id, name=agent_name, framework=framework or "custom", description="Auto-registered by ingestion")
            db.add(agent); db.flush()
    if agent:
        agent.last_seen_at = datetime.now(timezone.utc)
    return agent

# ---------- schemas ----------
class SignupIn(BaseModel):
    email: str = Field(..., min_length=3, max_length=320)
    password: str = Field(..., min_length=8, max_length=128)
    display_name: Optional[str] = None
class LoginIn(BaseModel):
    email: str; password: str
class ProjectIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: Optional[str] = ""
    organization_id: Optional[str] = None
class AgentIn(BaseModel):
    project_id: str
    name: str = Field(..., min_length=1, max_length=160)
    description: Optional[str] = ""
    framework: Optional[str] = "custom"
    integration_type: Optional[str] = Field("custom", pattern=r"^(custom|sdk|http)$")
class AgentPatch(BaseModel):
    name: Optional[str] = None; description: Optional[str] = None; framework: Optional[str] = None
    integration_type: Optional[str] = Field(None, pattern=r"^(custom|sdk|http)$")
class KeyIn(BaseModel):
    name: Optional[str] = "Default key"
class EventIn(BaseModel):
    event_type: str = Field(..., pattern=r"^[a-z][a-z0-9_]{0,59}$")
    name: Optional[str] = Field(None, max_length=200)
    input: Any = None; output: Any = None
    metadata: Optional[dict] = None
    timestamp: Optional[str] = None
    duration_ms: Optional[int] = Field(None, ge=0, le=86_400_000)
    status: Optional[str] = Field(None, pattern=r"^(running|success|failed)?$")
    client_event_id: Optional[str] = Field(None, max_length=128)
class IngestExecutionIn(BaseModel):
    agent_id: Optional[str] = None
    agent_name: Optional[str] = Field(None, max_length=160)
    framework: Optional[str] = Field(None, max_length=80)
    status: Optional[str] = Field("running", pattern=r"^(running|success|failed)$")
    input: Any = None; output: Any = None
    model: Optional[str] = Field(None, max_length=120)
    prompt_tokens: Optional[int] = Field(None, ge=0, le=10_000_000)
    completion_tokens: Optional[int] = Field(None, ge=0, le=10_000_000)
    estimated_cost: Optional[float] = Field(None, ge=0)
    error: Optional[str] = Field(None, max_length=20000)
    source: Optional[str] = Field("sdk", max_length=40)
    metadata: Optional[dict] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    duration_ms: Optional[int] = Field(None, ge=0, le=86_400_000)
    client_execution_id: Optional[str] = Field(None, max_length=128)
    events: Optional[list[EventIn]] = Field(None, max_length=500)
class CompleteIn(BaseModel):
    status: str = Field(..., pattern="^(success|failed)$")
    output: Any = None; error: Optional[str] = Field(None, max_length=20000)
    model: Optional[str] = Field(None, max_length=120)
    prompt_tokens: Optional[int] = Field(None, ge=0, le=10_000_000); completion_tokens: Optional[int] = Field(None, ge=0, le=10_000_000)
    estimated_cost: Optional[float] = Field(None, ge=0)
    duration_ms: Optional[int] = Field(None, ge=0, le=86_400_000)
    completed_at: Optional[str] = None
class TestEventIn(BaseModel):
    agent_id: Optional[str] = None
    integration: Optional[str] = Field(None, pattern=r"^(python|javascript|typescript|http|opentelemetry)$")

# ---------- health / meta ----------
@app.get("/health")
def health(db: Session = Depends(get_db)):
    """Public health probe: liveness + DB reachability only. No secrets, no
    connection strings, no internal topology beyond coarse feature flags."""
    try:
        db.execute(sa_text("SELECT 1")); db_status = "ok"
    except Exception:
        db_status = "error"
    return {"status": "ok" if db_status == "ok" else "degraded", "service": "agentops-api", "version": "0.4.0",
            "database": db_status, "environment": ENVIRONMENT,
            "auth": {"supabase_configured": supabase_configured(), "local_auth_enabled": ALLOW_LOCAL_AUTH},
            "rate_limiter": "redis" if type(_ratelimit.limiter).__name__ == "RedisLimiter" else "memory"}
@app.get("/api/v1/pricing")
def pricing(): return {"models_usd_per_1m_tokens": known_models(), "note": "Costs are estimates based on list pricing; adjust with PRICING_JSON."}

# ---------- auth (local accounts; Supabase JWTs also accepted) ----------
def _require_local_auth():
    if not ALLOW_LOCAL_AUTH:
        raise HTTPException(403, "Local authentication is disabled on this deployment. Please use Supabase Auth.")

@app.post("/api/v1/auth/signup", status_code=201)
def signup(body: SignupIn, db: Session = Depends(get_db)):
    _require_local_auth()
    email = body.email.strip().lower()
    if "@" not in email: raise HTTPException(422, "Enter a valid email address.")
    if db.query(Profile).filter(Profile.email == email).first(): raise HTTPException(409, "An account with this email already exists.")
    u = Profile(email=email, display_name=body.display_name, password_hash=hash_password(body.password))
    db.add(u); db.flush()
    _personal_org(db, u)  # Phase 4: every user starts with a personal org + Free plan
    db.commit(); db.refresh(u)
    return {"access_token": create_user_token(u.id, u.email), "token_type": "bearer",
            "user": {"id": u.id, "email": u.email, "display_name": u.display_name, "created_at": iso(u.created_at)}}

@app.post("/api/v1/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    _require_local_auth()
    u = db.query(Profile).filter(Profile.email == body.email.strip().lower()).first()
    if not u or not u.password_hash or not verify_password(body.password, u.password_hash):
        raise HTTPException(401, "Invalid email or password.")
    return {"access_token": create_user_token(u.id, u.email), "token_type": "bearer",
            "user": {"id": u.id, "email": u.email, "display_name": u.display_name, "created_at": iso(u.created_at)}}

@app.get("/api/v1/me")
def me(user: Profile = Depends(get_current_user)):
    return {"id": user.id, "email": user.email, "display_name": user.display_name, "created_at": iso(user.created_at),
            "auth_mode": "supabase" if supabase_configured() else "local"}

class MePatch(BaseModel):
    display_name: Optional[str] = None
@app.patch("/api/v1/me")
def patch_me(body: MePatch, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.display_name is not None: user.display_name = body.display_name[:120]
    db.commit(); db.refresh(user)
    return {"id": user.id, "email": user.email, "display_name": user.display_name, "created_at": iso(user.created_at)}

class PasswordIn(BaseModel):
    current_password: str; new_password: str = Field(..., min_length=8, max_length=128)
@app.post("/api/v1/me/password")
def change_password(body: PasswordIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    if not user.password_hash: raise HTTPException(400, "Password is managed by your identity provider (Supabase).")
    if not verify_password(body.current_password, user.password_hash): raise HTTPException(401, "Current password is incorrect.")
    user.password_hash = hash_password(body.new_password); db.commit()
    return {"ok": True}

# ---------- projects ----------
@app.post("/api/v1/projects", status_code=201)
def create_project(body: ProjectIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.organization_id:
        org, _ = require_org(db, user, body.organization_id)
        org_id = org.id
    else:
        org_id = _personal_org(db, user).id
    p = Project(user_id=user.id, organization_id=org_id, name=body.name.strip(), description=body.description or "")
    db.add(p); db.commit(); db.refresh(p)
    return {"id": p.id, "user_id": p.user_id, "organization_id": p.organization_id, "name": p.name, "description": p.description, "created_at": iso(p.created_at)}

@app.get("/api/v1/projects")
def list_projects(user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    ids = user_project_ids(db, user)
    out = []
    for p in db.query(Project).filter(Project.id.in_(ids)).order_by(Project.created_at).all():
        out.append({"id": p.id, "user_id": p.user_id, "organization_id": p.organization_id, "name": p.name, "description": p.description,
                    "created_at": iso(p.created_at),
                    "agent_count": db.query(Agent).filter(Agent.project_id == p.id).count(),
                    "execution_count": db.query(Execution).filter(Execution.project_id == p.id).count()})
    return out

@app.patch("/api/v1/projects/{project_id}")
def patch_project(project_id: str, body: ProjectIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    p = require_project(db, user, project_id); p.name = body.name.strip(); p.description = body.description or ""
    db.commit(); db.refresh(p)
    return {"id": p.id, "name": p.name, "description": p.description, "created_at": iso(p.created_at)}

@app.delete("/api/v1/projects/{project_id}")
def delete_project(project_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    p = require_project(db, user, project_id); db.delete(p); db.commit(); return {"ok": True}

# ---------- Phase 4: organizations ----------
class OrgIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)

class InviteIn(BaseModel):
    email: str = Field(..., min_length=3, max_length=320)
    role: str = Field("member", pattern=r"^(member|admin)$")

class AcceptInviteIn(BaseModel):
    token: str = Field(..., min_length=10, max_length=300)

class MemberRoleIn(BaseModel):
    role: str = Field(..., pattern=r"^(admin|member)$")

def _org_out(db, org: Organization, role: str):
    return {"id": org.id, "name": org.name, "is_personal": bool(org.is_personal), "role": role,
            "created_at": iso(org.created_at),
            "member_count": db.query(OrganizationMember).filter(OrganizationMember.organization_id == org.id).count(),
            "project_count": db.query(Project).filter(Project.organization_id == org.id).count()}

@app.get("/api/v1/organizations")
def list_organizations(user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    _personal_org(db, user); db.commit()
    out = []
    for m in db.query(OrganizationMember).filter(OrganizationMember.profile_id == user.id).all():
        org = db.query(Organization).filter(Organization.id == m.organization_id).first()
        if org: out.append(_org_out(db, org, m.role))
    return out

@app.post("/api/v1/organizations", status_code=201)
def create_organization(body: OrgIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    org = Organization(name=body.name.strip(), is_personal=False)
    db.add(org); db.flush()
    db.add(OrganizationMember(organization_id=org.id, profile_id=user.id, role="owner"))
    _ensure_subscription(db, org)
    db.commit(); db.refresh(org)
    return _org_out(db, org, "owner")

@app.post("/api/v1/organizations/accept-invitation")
def accept_invitation(body: AcceptInviteIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    token_hash = hashlib.sha256(body.token.strip().encode()).hexdigest()
    inv = db.query(OrganizationInvitation).filter(OrganizationInvitation.token_hash == token_hash).first()
    if not inv or inv.status != "pending":
        raise HTTPException(404, "Invitation not found or already used.")
    if inv.expires_at and (inv.expires_at if inv.expires_at.tzinfo else inv.expires_at.replace(tzinfo=timezone.utc)) < datetime.now(timezone.utc):
        inv.status = "expired"; db.commit()
        raise HTTPException(410, "This invitation has expired. Ask the organization owner to invite you again.")
    existing = org_role(db, user, inv.organization_id)
    if existing:
        return {"ok": True, "organization_id": inv.organization_id, "role": existing, "already_member": True}
    db.add(OrganizationMember(organization_id=inv.organization_id, profile_id=user.id, role=inv.role))
    inv.status = "accepted"; inv.accepted_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True, "organization_id": inv.organization_id, "role": inv.role}

@app.get("/api/v1/organizations/{org_id}")
def get_organization(org_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    org, role = require_org(db, user, org_id)
    return _org_out(db, org, role)

@app.patch("/api/v1/organizations/{org_id}")
def patch_organization(org_id: str, body: OrgIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    org, _ = require_org(db, user, org_id, "admin")
    org.name = body.name.strip(); org.updated_at = datetime.now(timezone.utc)
    db.commit(); db.refresh(org)
    return _org_out(db, org, org_role(db, user, org.id))

@app.delete("/api/v1/organizations/{org_id}")
def delete_organization(org_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    org, role = require_org(db, user, org_id, "owner")
    if org.is_personal:
        raise HTTPException(400, "Your personal organization cannot be deleted.")
    # FK-safe teardown: detach projects (creators keep access to their own
    # projects), drop the subscription row; members/invitations cascade.
    db.query(Project).filter(Project.organization_id == org.id).update({"organization_id": None}, synchronize_session=False)
    db.query(Subscription).filter(Subscription.organization_id == org.id).delete(synchronize_session=False)
    db.flush()
    db.delete(org); db.commit()
    return {"ok": True}

@app.get("/api/v1/organizations/{org_id}/members")
def list_members(org_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    require_org(db, user, org_id)
    out = []
    for m in db.query(OrganizationMember).filter(OrganizationMember.organization_id == org_id).order_by(OrganizationMember.created_at).all():
        p = db.query(Profile).filter(Profile.id == m.profile_id).first()
        out.append({"id": m.id, "profile_id": m.profile_id, "email": p.email if p else None,
                    "display_name": p.display_name if p else None, "role": m.role, "created_at": iso(m.created_at)})
    return out

@app.patch("/api/v1/organizations/{org_id}/members/{member_id}")
def patch_member_role(org_id: str, member_id: str, body: MemberRoleIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    require_org(db, user, org_id, "owner")
    m = db.query(OrganizationMember).filter(OrganizationMember.id == member_id, OrganizationMember.organization_id == org_id).first()
    if not m: raise HTTPException(404, "Member not found.")
    if m.role == "owner": raise HTTPException(400, "Ownership cannot be transferred through role change.")
    m.role = body.role
    db.commit(); db.refresh(m)
    return {"id": m.id, "profile_id": m.profile_id, "role": m.role}

@app.delete("/api/v1/organizations/{org_id}/members/{member_id}")
def remove_member(org_id: str, member_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    _, actor_role = require_org(db, user, org_id, "admin")
    m = db.query(OrganizationMember).filter(OrganizationMember.id == member_id, OrganizationMember.organization_id == org_id).first()
    if not m: raise HTTPException(404, "Member not found.")
    if m.role == "owner": raise HTTPException(400, "The organization owner cannot be removed.")
    if actor_role != "owner" and m.profile_id != user.id and m.role == "admin":
        raise HTTPException(403, "Admins can only remove members, not other admins.")
    db.delete(m); db.commit()
    return {"ok": True}

def _invite_out(inv: OrganizationInvitation, token: Optional[str] = None):
    o = {"id": inv.id, "organization_id": inv.organization_id, "email": inv.email, "role": inv.role,
         "status": inv.status, "expires_at": iso(inv.expires_at), "created_at": iso(inv.created_at)}
    if token: o["invitation_token"] = token
    return o

@app.get("/api/v1/organizations/{org_id}/invitations")
def list_invitations(org_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    require_org(db, user, org_id, "admin")
    return [_invite_out(i) for i in db.query(OrganizationInvitation).filter(OrganizationInvitation.organization_id == org_id).order_by(desc(OrganizationInvitation.created_at)).all()]

@app.post("/api/v1/organizations/{org_id}/invitations", status_code=201)
def create_invitation(org_id: str, body: InviteIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    require_org(db, user, org_id, "admin")
    email = body.email.strip().lower()
    if "@" not in email: raise HTTPException(422, "Enter a valid email address.")
    import secrets as _secrets
    token = _secrets.token_urlsafe(32)
    inv = OrganizationInvitation(organization_id=org_id, email=email, role=body.role,
                                 token_hash=hashlib.sha256(token.encode()).hexdigest(),
                                 status="pending", invited_by=user.id,
                                 expires_at=datetime.now(timezone.utc) + timedelta(days=7))
    db.add(inv); db.commit(); db.refresh(inv)
    # Token is shown once (it would normally be emailed; SMTP delivery of
    # invitations is not configured by default — see docs/INTEGRATIONS.md).
    return _invite_out(inv, token)

@app.delete("/api/v1/organizations/{org_id}/invitations/{invitation_id}")
def revoke_invitation(org_id: str, invitation_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    require_org(db, user, org_id, "admin")
    inv = db.query(OrganizationInvitation).filter(OrganizationInvitation.id == invitation_id, OrganizationInvitation.organization_id == org_id).first()
    if not inv: raise HTTPException(404, "Invitation not found.")
    inv.status = "revoked"; db.commit()
    return {"ok": True}

# ---------- api keys ----------
@app.post("/api/v1/projects/{project_id}/api-keys", status_code=201)
def create_key(project_id: str, body: KeyIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    require_project(db, user, project_id)
    plain, h, prefix = generate_api_key()
    k = ApiKey(project_id=project_id, name=body.name or "Default key", key_hash=h, key_prefix=prefix)
    db.add(k); db.commit(); db.refresh(k)
    return {"id": k.id, "project_id": k.project_id, "name": k.name, "key_prefix": k.key_prefix,
            "created_at": iso(k.created_at), "api_key": plain,
            "warning": "Store this key now — it will not be shown again. Never commit it to a repository."}

@app.get("/api/v1/projects/{project_id}/api-keys")
def list_keys(project_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    require_project(db, user, project_id)
    return [{"id": k.id, "project_id": k.project_id, "name": k.name, "key_prefix": k.key_prefix,
             "created_at": iso(k.created_at), "last_used_at": iso(k.last_used_at), "revoked_at": iso(k.revoked_at)}
            for k in db.query(ApiKey).filter(ApiKey.project_id == project_id).order_by(desc(ApiKey.created_at)).all()]

@app.post("/api/v1/projects/{project_id}/api-keys/{key_id}/revoke")
def revoke_key(project_id: str, key_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    require_project(db, user, project_id)
    k = db.query(ApiKey).filter(ApiKey.id == key_id, ApiKey.project_id == project_id).first()
    if not k: raise HTTPException(404, "API key not found.")
    k.revoked_at = datetime.now(timezone.utc); db.commit(); return {"ok": True}

@app.post("/api/v1/projects/{project_id}/api-keys/{key_id}/rotate", status_code=201)
def rotate_key(project_id: str, key_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    require_project(db, user, project_id)
    old = db.query(ApiKey).filter(ApiKey.id == key_id, ApiKey.project_id == project_id).first()
    if not old: raise HTTPException(404, "API key not found.")
    old.revoked_at = datetime.now(timezone.utc)
    plain, h, prefix = generate_api_key()
    k = ApiKey(project_id=project_id, name=old.name, key_hash=h, key_prefix=prefix)
    db.add(k); db.commit(); db.refresh(k)
    return {"id": k.id, "project_id": k.project_id, "name": k.name, "key_prefix": k.key_prefix,
            "created_at": iso(k.created_at), "api_key": plain,
            "warning": "The old key has been revoked. Store the new key now — it will not be shown again."}

# ---------- agents ----------
@app.post("/api/v1/agents", status_code=201)
def create_agent(body: AgentIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    require_project(db, user, body.project_id)
    a = Agent(project_id=body.project_id, name=body.name.strip(), description=body.description or "", framework=body.framework or "custom", integration_type=body.integration_type or "custom")
    db.add(a); db.commit(); db.refresh(a); return agent_out(db, a)

@app.get("/api/v1/agents")
def list_agents(project_id: Optional[str] = None, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(Agent)
    if project_id:
        require_project(db, user, project_id); q = q.filter(Agent.project_id == project_id)
    else:
        q = q.filter(Agent.project_id.in_(user_project_ids(db, user)))
    return agents_out(db, q.order_by(desc(Agent.created_at)).all())

@app.get("/api/v1/agents/{agent_id}")
def get_agent(agent_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    a = db.query(Agent).filter(Agent.id == agent_id).first()
    if not a or a.project_id not in user_project_ids(db, user): raise HTTPException(404, "Agent not found.")
    return agent_out(db, a)

@app.patch("/api/v1/agents/{agent_id}")
def patch_agent(agent_id: str, body: AgentPatch, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    a = db.query(Agent).filter(Agent.id == agent_id).first()
    if not a or a.project_id not in user_project_ids(db, user): raise HTTPException(404, "Agent not found.")
    if body.name is not None: a.name = body.name
    if body.description is not None: a.description = body.description
    if body.framework is not None: a.framework = body.framework
    if body.integration_type is not None: a.integration_type = body.integration_type
    db.commit(); db.refresh(a); return agent_out(db, a)

@app.delete("/api/v1/agents/{agent_id}")
def delete_agent(agent_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    a = db.query(Agent).filter(Agent.id == agent_id).first()
    if not a or a.project_id not in user_project_ids(db, user): raise HTTPException(404, "Agent not found.")
    db.delete(a); db.commit(); return {"ok": True}

# ---------- tracing helpers (Phase 2) ----------
SPAN_TYPE_FOR_EVENT = {"llm_call": "llm", "tool_invocation": "tool", "tool_response": "tool",
                       "started": "custom", "final_response": "custom", "completed": "custom",
                       "failed": "custom", "error": "error"}
EVENT_TYPE_FOR_SPAN = {"llm": "llm_call", "tool": "tool_invocation", "error": "error"}

def trace_out(t: Trace):
    return {"id": t.id, "trace_id": t.id, "project_id": t.project_id, "agent_id": t.agent_id,
            "execution_id": t.execution_id, "client_trace_id": t.client_trace_id, "name": t.name,
            "status": t.status, "started_at": iso(t.started_at), "completed_at": iso(t.completed_at),
            "duration_ms": t.duration_ms,
            "metadata": json.loads(t.metadata_json) if t.metadata_json else None}

def span_out(s: Span):
    return {"id": s.id, "span_id": s.id, "trace_id": s.trace_id, "parent_span_id": s.parent_span_id,
            "client_span_id": s.client_span_id, "span_type": s.span_type, "name": s.name, "status": s.status,
            "input": s.input, "output": s.output, "model": s.model,
            "prompt_tokens": s.prompt_tokens, "completion_tokens": s.completion_tokens,
            "total_tokens": (s.prompt_tokens or 0) + (s.completion_tokens or 0) if (s.prompt_tokens is not None or s.completion_tokens is not None) else None,
            "estimated_cost": s.estimated_cost, "error_message": s.error_message,
            "started_at": iso(s.started_at), "completed_at": iso(s.completed_at), "duration_ms": s.duration_ms,
            "metadata": json.loads(s.metadata_json) if s.metadata_json else None}

def _ensure_trace(db, execution: Execution, name: Optional[str] = None, client_trace_id: Optional[str] = None) -> Trace:
    t = db.query(Trace).filter(Trace.execution_id == execution.id).first()
    if t: return t
    agent = db.query(Agent).filter(Agent.id == execution.agent_id).first() if execution.agent_id else None
    t = Trace(project_id=execution.project_id, agent_id=execution.agent_id, execution_id=execution.id,
              client_trace_id=client_trace_id,
              name=name or (agent.name if agent else "Execution"), status=execution.status,
              started_at=execution.started_at, completed_at=execution.completed_at,
              duration_ms=execution.duration_ms)
    db.add(t); db.flush()
    return t

def _sync_trace(db, execution: Execution):
    t = db.query(Trace).filter(Trace.execution_id == execution.id).first()
    if t:
        t.status = execution.status; t.completed_at = execution.completed_at; t.duration_ms = execution.duration_ms

def _backfill_execution_usage(db, execution: Execution):
    """If the execution itself carries no token usage but its spans do
    (typical for trace-mode SDK usage), roll span usage up to the execution
    so agent/dashboard aggregates — which read execution rows — stay honest.
    Only fills gaps; explicitly reported execution values always win, and
    model/cost are only derived when a priced llm span reported them."""
    if execution.prompt_tokens is not None and execution.completion_tokens is not None and execution.model:
        return
    t = execution.trace or db.query(Trace).filter(Trace.execution_id == execution.id).first()
    if not t:
        return
    spans = db.query(Span).filter(Span.trace_id == t.id).all()
    if execution.prompt_tokens is None:
        vals = [s.prompt_tokens for s in spans if s.prompt_tokens is not None]
        if vals: execution.prompt_tokens = sum(vals)
    if execution.completion_tokens is None:
        vals = [s.completion_tokens for s in spans if s.completion_tokens is not None]
        if vals: execution.completion_tokens = sum(vals)
    if not execution.model:
        for s in spans:
            if s.model:
                execution.model = s.model
                break
    if execution.prompt_tokens is not None or execution.completion_tokens is not None:
        execution.estimated_cost = execution.estimated_cost if execution.estimated_cost is not None else estimate_cost(execution.model, execution.prompt_tokens, execution.completion_tokens)

def _mirror_event_to_span(db, ev: ExecutionEvent):
    """Legacy events also appear as flat spans so the trace explorer works
    for SDK integrations that only send events. Explicitly-created spans are
    never duplicated (client_span_id namespaced by evt:)."""
    trace = db.query(Trace).filter(Trace.execution_id == ev.execution_id).first()
    if not trace: return
    # Server-generated lifecycle markers (trace-start/final/done) belong to the
    # classic timeline only — they are not recorded operations and must not
    # appear as pseudo-spans in the waterfall.
    if ev.client_event_id and ev.client_event_id.startswith("trace-"):
        return
    client_span_id = f"evt:{ev.client_event_id}" if ev.client_event_id else None
    if client_span_id and db.query(Span).filter(Span.trace_id == trace.id, Span.client_span_id == client_span_id).first():
        return
    meta = json.loads(ev.metadata_json) if ev.metadata_json else None
    ts = ev.timestamp if ev.timestamp.tzinfo else ev.timestamp.replace(tzinfo=timezone.utc)
    failed = ev.status == "failed" or ev.event_type in ("failed", "error")
    db.add(Span(trace_id=trace.id, project_id=trace.project_id, client_span_id=client_span_id,
                span_type=SPAN_TYPE_FOR_EVENT.get(ev.event_type, "custom"), name=ev.name or ev.event_type,
                status="failed" if failed else (ev.status or "success"),
                input=ev.input, output=ev.output,
                model=(meta or {}).get("model") if isinstance(meta, dict) else None,
                error_message=ev.output if failed else None,
                started_at=ts, completed_at=ts, duration_ms=ev.duration_ms,
                metadata_json=ev.metadata_json))

def _mirror_span_to_event(db, span: Span):
    """Explicit spans also appear in the classic execution timeline."""
    trace = span.trace or db.query(Trace).filter(Trace.id == span.trace_id).first()
    if not trace or not trace.execution_id: return
    client_event_id = f"span:{span.client_span_id}" if span.client_span_id else None
    if client_event_id and db.query(ExecutionEvent).filter(
            ExecutionEvent.execution_id == trace.execution_id,
            ExecutionEvent.client_event_id == client_event_id).first():
        return
    ts = span.started_at if span.started_at.tzinfo else span.started_at.replace(tzinfo=timezone.utc)
    out = span.error_message if span.status == "failed" and span.error_message else span.output
    db.add(ExecutionEvent(execution_id=trace.execution_id,
                          event_type=EVENT_TYPE_FOR_SPAN.get(span.span_type, "custom"),
                          name=span.name, input=span.input, output=out,
                          timestamp=ts, duration_ms=span.duration_ms, status=span.status,
                          client_event_id=client_event_id,
                          metadata_json=json.dumps({"span_id": span.id, "span_type": span.span_type, "model": span.model}) if span.model else json.dumps({"span_id": span.id, "span_type": span.span_type})))

# ---------- ingestion ----------
def _add_event(db, execution_id, ev: EventIn):
    """Insert an event, honouring client_event_id idempotency (SDK retries
    must not create duplicates). Returns (event, created?)."""
    if ev.client_event_id:
        existing = db.query(ExecutionEvent).filter(
            ExecutionEvent.execution_id == execution_id,
            ExecutionEvent.client_event_id == ev.client_event_id).first()
        if existing: return existing, False
    e = ExecutionEvent(execution_id=execution_id, event_type=ev.event_type, name=ev.name,
                       input=to_text(ev.input), output=to_text(ev.output),
                       metadata_json=json.dumps(ev.metadata) if ev.metadata else None,
                       timestamp=parse_dt(ev.timestamp) or datetime.now(timezone.utc),
                       duration_ms=ev.duration_ms, status=ev.status,
                       client_event_id=ev.client_event_id)
    db.add(e); db.flush()
    _mirror_event_to_span(db, e)
    return e, True

def _apply_cost(e: Execution, model, pt, ct, supplied):
    e.estimated_cost = supplied if supplied is not None else estimate_cost(model, pt, ct)

@app.post("/api/v1/ingest/executions", status_code=201)
def ingest_execution(body: IngestExecutionIn, request: Request, response: Response, db: Session = Depends(get_db)):
    _, project = get_ingest_auth(request, db)
    # Idempotency: a retry with the same client_execution_id returns the
    # original execution instead of creating a duplicate.
    if body.client_execution_id:
        existing = db.query(Execution).filter(
            Execution.project_id == project.id,
            Execution.client_execution_id == body.client_execution_id).first()
        if existing:
            response.status_code = 200
            tr = db.query(Trace).filter(Trace.execution_id == existing.id).first()
            return {"execution": exec_out(existing), "execution_id": existing.id,
                    "agent_id": existing.agent_id, "trace_id": tr.id if tr else None, "deduplicated": True}
    body_len = len(getattr(request, "_body", b"") or b"")
    enforce_creation_limits(db, project, new_bytes=body_len,
                            new_tokens=(body.prompt_tokens or 0) + (body.completion_tokens or 0))
    agent = resolve_agent(db, project, body.agent_id, body.agent_name, body.framework)
    started = parse_dt(body.started_at) or datetime.now(timezone.utc)
    completed = parse_dt(body.completed_at) if body.completed_at else (datetime.now(timezone.utc) if body.status != "running" else None)
    duration = body.duration_ms
    if duration is None and completed and started:
        duration = int((completed - started).total_seconds() * 1000)
    e = Execution(project_id=project.id, agent_id=agent.id if agent else None, status=body.status, ingest_bytes=body_len,
                  input=to_text(body.input), output=to_text(body.output), model=body.model,
                  prompt_tokens=body.prompt_tokens, completion_tokens=body.completion_tokens,
                  error=body.error, source=body.source or "sdk",
                  client_execution_id=body.client_execution_id,
                  metadata_json=json.dumps(body.metadata) if body.metadata else None,
                  started_at=started, completed_at=completed, duration_ms=duration)
    _apply_cost(e, body.model, body.prompt_tokens, body.completion_tokens, body.estimated_cost)
    db.add(e); db.flush()
    tr = _ensure_trace(db, e, client_trace_id=body.client_execution_id)
    for ev in (body.events or []): _add_event(db, e.id, ev)
    db.commit(); db.refresh(e)
    if e.status in ("success", "failed"):
        _evaluate_execution_alerts(db, e)
    return {"execution": exec_out(e), "execution_id": e.id, "agent_id": agent.id if agent else None, "trace_id": tr.id}

@app.post("/api/v1/ingest/executions/{execution_id}/events", status_code=201)
def ingest_event(execution_id: str, body: EventIn, request: Request, response: Response, db: Session = Depends(get_db)):
    _, project = get_ingest_auth(request, db)
    e = db.query(Execution).filter(Execution.id == execution_id, Execution.project_id == project.id).first()
    if not e: raise HTTPException(404, "Execution not found for this API key's project.")
    ev, created = _add_event(db, e.id, body)
    if not created:
        db.commit(); response.status_code = 200; return event_out(ev)
    if e.completed_at is not None:
        db.rollback(); raise HTTPException(409, "Execution is already completed; new events are not accepted.")
    db.commit(); db.refresh(ev)
    return event_out(ev)

@app.post("/api/v1/ingest/events", status_code=201)
def ingest_event_flat(body: dict, request: Request, response: Response, db: Session = Depends(get_db)):
    # Convenience form: {execution_id, event_type, ...}
    _, project = get_ingest_auth(request, db)
    ex_id = body.get("execution_id")
    if not ex_id or not body.get("event_type"): raise HTTPException(422, "execution_id and event_type are required.")
    e = db.query(Execution).filter(Execution.id == ex_id, Execution.project_id == project.id).first()
    if not e: raise HTTPException(404, "Execution not found for this API key's project.")
    ev_in = EventIn(event_type=body["event_type"], name=body.get("name"), input=body.get("input"), output=body.get("output"),
                    metadata=body.get("metadata"), timestamp=body.get("timestamp"), duration_ms=body.get("duration_ms"),
                    status=body.get("status"), client_event_id=body.get("client_event_id"))
    ev, created = _add_event(db, e.id, ev_in)
    if not created:
        db.commit(); response.status_code = 200; return event_out(ev)
    if e.completed_at is not None:
        db.rollback(); raise HTTPException(409, "Execution is already completed; new events are not accepted.")
    db.commit(); db.refresh(ev)
    return event_out(ev)

@app.post("/api/v1/ingest/executions/{execution_id}/complete")
def complete_execution(execution_id: str, body: CompleteIn, request: Request, db: Session = Depends(get_db)):
    _, project = get_ingest_auth(request, db)
    e = db.query(Execution).filter(Execution.id == execution_id, Execution.project_id == project.id).first()
    if not e: raise HTTPException(404, "Execution not found for this API key's project.")
    if e.completed_at is not None:
        raise HTTPException(409, "Execution is already completed; a second complete call is rejected.")
    _started = e.started_at if e.started_at.tzinfo else e.started_at.replace(tzinfo=timezone.utc)
    if body.completed_at and parse_dt(body.completed_at) < _started:
        raise HTTPException(422, "completed_at must not be before started_at.")
    e.status = body.status
    if body.output is not None: e.output = to_text(body.output)
    if body.error is not None: e.error = body.error
    if body.model: e.model = body.model
    if body.prompt_tokens is not None: e.prompt_tokens = body.prompt_tokens
    if body.completion_tokens is not None: e.completion_tokens = body.completion_tokens
    e.completed_at = parse_dt(body.completed_at) or datetime.now(timezone.utc)
    e.duration_ms = body.duration_ms if body.duration_ms is not None else int((e.completed_at - _started).total_seconds() * 1000)
    e.estimated_cost = body.estimated_cost if body.estimated_cost is not None else estimate_cost(e.model, e.prompt_tokens, e.completion_tokens)
    if e.agent_id:
        a = db.query(Agent).filter(Agent.id == e.agent_id).first()
        if a: a.last_seen_at = datetime.now(timezone.utc)
    _ensure_trace(db, e); _sync_trace(db, e); _backfill_execution_usage(db, e)
    db.commit(); db.refresh(e)
    _evaluate_execution_alerts(db, e)
    return exec_out(e)

# ---------- executions (authenticated reads) ----------
@app.get("/api/v1/executions")
def list_executions(project_id: Optional[str] = None, agent_id: Optional[str] = None, status: Optional[str] = None,
                    q: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None,
                    trace_id: Optional[str] = None, model: Optional[str] = None, has_error: bool = False,
                    span_type: Optional[str] = None,
                    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                    user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    query = db.query(Execution)
    if project_id:
        require_project(db, user, project_id); query = query.filter(Execution.project_id == project_id)
    else:
        query = query.filter(Execution.project_id.in_(user_project_ids(db, user)))
    scoped = [project_id] if project_id else user_project_ids(db, user)
    if agent_id: query = query.filter(Execution.agent_id == agent_id)
    if status: query = query.filter(Execution.status == status)
    if model: query = query.filter(Execution.model.ilike(f"%{model}%"))
    if has_error: query = query.filter(or_(Execution.status == "failed", Execution.error.isnot(None)))
    if trace_id:
        tr = db.query(Trace).filter(or_(Trace.id == trace_id, Trace.client_trace_id == trace_id)).first()
        if tr and tr.project_id in scoped and tr.execution_id:
            query = query.filter(Execution.id == tr.execution_id)
        else:
            query = query.filter(Execution.id == "__no_such_trace__")
    if span_type:
        exec_ids = [t.execution_id for t in db.query(Trace).join(Span, Span.trace_id == Trace.id)
                    .filter(Span.span_type == span_type, Trace.project_id.in_(scoped)).all() if t.execution_id]
        query = query.filter(Execution.id.in_(exec_ids))
    if date_from: query = query.filter(Execution.started_at >= parse_dt(date_from))
    if date_to: query = query.filter(Execution.started_at <= parse_dt(date_to))
    if q:
        like = f"%{q}%"
        agent_ids = [a.id for a in db.query(Agent).filter(Agent.name.ilike(like)).all()]
        conds = [Execution.id.ilike(like), Execution.input.ilike(like), Execution.output.ilike(like), Execution.model.ilike(like)]
        if agent_ids: conds.append(Execution.agent_id.in_(agent_ids))
        query = query.filter(or_(*conds))
    total = query.count()
    rows = query.order_by(desc(Execution.started_at)).offset(offset).limit(limit).all()
    scoped_pids = [project_id] if project_id else user_project_ids(db, user)
    agent_map = {a.id: a.name for a in db.query(Agent).filter(Agent.project_id.in_(scoped_pids)).all()}
    items = []
    for e in rows:
        o = exec_out(e); o["agent_name"] = agent_map.get(e.agent_id); items.append(o)
    return {"items": items, "total": total, "limit": limit, "offset": offset}

@app.get("/api/v1/executions/{execution_id}")
def get_execution(execution_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    e = db.query(Execution).filter(Execution.id == execution_id).first()
    if not e or e.project_id not in user_project_ids(db, user): raise HTTPException(404, "Execution not found.")
    o = exec_out(e)
    a = db.query(Agent).filter(Agent.id == e.agent_id).first() if e.agent_id else None
    o["agent_name"] = a.name if a else None
    o["agent"] = agent_out(db, a) if a else None
    o["events"] = [event_out(ev) for ev in e.events]
    _tr = db.query(Trace).filter(Trace.execution_id == e.id).first()
    o["trace_id"] = _tr.id if _tr else None
    o["client_trace_id"] = _tr.client_trace_id if _tr else None
    return o

# ---------- dashboard test event (creates clearly-labelled test data, no key needed) ----------
@app.post("/api/v1/projects/{project_id}/test-event", status_code=201)
def test_event(project_id: str, body: TestEventIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    require_project(db, user, project_id)
    agent = None
    if body.agent_id:
        agent = db.query(Agent).filter(Agent.id == body.agent_id, Agent.project_id == project_id).first()
        if not agent: raise HTTPException(404, "Agent not found.")
    else:
        agent = db.query(Agent).filter(Agent.project_id == project_id).order_by(desc(Agent.created_at)).first()
        if not agent: raise HTTPException(400, "Register an agent first, then send a test event.")
    started = datetime.now(timezone.utc)
    label = {"python": "Python SDK", "javascript": "JavaScript SDK", "typescript": "TypeScript SDK",
             "http": "HTTP API", "opentelemetry": "OpenTelemetry"}.get(body.integration or "", "dashboard")
    e = Execution(project_id=project_id, agent_id=agent.id, status="success",
                  input=f"Where is my order? (test event — {label})", output=f"Your order will arrive tomorrow. (test event — {label})",
                  model="gpt-4o-mini", prompt_tokens=42, completion_tokens=18, source="dashboard_test",
                  metadata_json=json.dumps({"integration": body.integration or "dashboard", "test_event": True}),
                  started_at=started, completed_at=started + timedelta(milliseconds=1840), duration_ms=1840)
    e.estimated_cost = estimate_cost(e.model, e.prompt_tokens, e.completion_tokens)
    db.add(e); db.flush()
    _ensure_trace(db, e)
    for et, nm, inp, outp, dur, off in [
        ("started", "Execution started", "Where is my order?", None, None, 0),
        ("llm_call", "LLM call — gpt-4o-mini", "Where is my order?", "Your order will arrive tomorrow.", 1240, 120),
        ("tool_invocation", "Tool call — track_order", '{"order_id": "A-1024"}', None, None, 1380),
        ("tool_response", "Tool response — track_order", None, '{"status": "shipped", "eta": "tomorrow"}', 320, 1400),
        ("final_response", "Final response", None, "Your order will arrive tomorrow.", None, 1750),
        ("completed", "Execution completed", None, None, None, 1840)]:
        db.add(ExecutionEvent(execution_id=e.id, event_type=et, name=nm, input=inp, output=outp,
                              timestamp=started + timedelta(milliseconds=off), duration_ms=dur, status="success"))
    db.flush()
    for ev in list(e.events): _mirror_event_to_span(db, ev)
    agent.last_seen_at = datetime.now(timezone.utc)
    db.commit(); db.refresh(e)
    return exec_out(e)

# ---------- Phase 2: trace & span ingestion (API-key auth) ----------
class SpanIn(BaseModel):
    client_span_id: Optional[str] = Field(None, max_length=128)
    parent_client_span_id: Optional[str] = Field(None, max_length=128)
    span_type: str = Field("custom", pattern=r"^[a-z][a-z0-9_]{0,39}$")
    name: str = Field(..., min_length=1, max_length=300)
    status: Optional[str] = Field("success", pattern=r"^(running|success|failed)$")
    input: Any = None; output: Any = None
    model: Optional[str] = Field(None, max_length=120)
    prompt_tokens: Optional[int] = Field(None, ge=0, le=10_000_000)
    completion_tokens: Optional[int] = Field(None, ge=0, le=10_000_000)
    estimated_cost: Optional[float] = Field(None, ge=0)
    error_message: Optional[str] = Field(None, max_length=20000)
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    duration_ms: Optional[int] = Field(None, ge=0, le=86_400_000)
    metadata: Optional[dict] = None

class TraceIn(BaseModel):
    agent_id: Optional[str] = None
    agent_name: Optional[str] = Field(None, max_length=160)
    framework: Optional[str] = Field(None, max_length=80)
    name: Optional[str] = Field(None, max_length=300)
    status: Optional[str] = Field("running", pattern=r"^(running|success|failed)$")
    input: Any = None; output: Any = None
    model: Optional[str] = Field(None, max_length=120)
    prompt_tokens: Optional[int] = Field(None, ge=0, le=10_000_000)
    completion_tokens: Optional[int] = Field(None, ge=0, le=10_000_000)
    estimated_cost: Optional[float] = Field(None, ge=0)
    error: Optional[str] = Field(None, max_length=20000)
    client_trace_id: Optional[str] = Field(None, max_length=128)
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    duration_ms: Optional[int] = Field(None, ge=0, le=86_400_000)
    metadata: Optional[dict] = None
    spans: Optional[list[SpanIn]] = Field(None, max_length=1000)

class TraceCompleteIn(BaseModel):
    status: str = Field(..., pattern="^(success|failed)$")
    output: Any = None; error: Optional[str] = Field(None, max_length=20000)
    model: Optional[str] = Field(None, max_length=120)
    prompt_tokens: Optional[int] = Field(None, ge=0, le=10_000_000)
    completion_tokens: Optional[int] = Field(None, ge=0, le=10_000_000)
    estimated_cost: Optional[float] = Field(None, ge=0)
    duration_ms: Optional[int] = Field(None, ge=0, le=86_400_000)
    completed_at: Optional[str] = None
    spans: Optional[list[SpanIn]] = Field(None, max_length=1000)

def _create_span(db, trace: Trace, sp: SpanIn):
    """Create a span (idempotent by client_span_id), resolving/adopting
    parent-child links that arrive child-first, and mirror to the classic
    execution timeline. Returns (span, created)."""
    if sp.client_span_id:
        existing = db.query(Span).filter(Span.trace_id == trace.id, Span.client_span_id == sp.client_span_id).first()
        if existing: return existing, False
    parent_id = None
    if sp.parent_client_span_id:
        parent = db.query(Span).filter(Span.trace_id == trace.id, Span.client_span_id == sp.parent_client_span_id).first()
        if parent: parent_id = parent.id
    started = parse_dt(sp.started_at) or datetime.now(timezone.utc)
    completed = parse_dt(sp.completed_at) if sp.completed_at else (started if sp.status != "running" else None)
    duration = sp.duration_ms
    if duration is None and completed:
        duration = max(0, int((completed - started).total_seconds() * 1000))
    s = Span(trace_id=trace.id, project_id=trace.project_id, parent_span_id=parent_id,
             parent_client_span_id=sp.parent_client_span_id, client_span_id=sp.client_span_id,
             span_type=sp.span_type, name=sp.name, status=sp.status or "success",
             input=to_text(sp.input), output=to_text(sp.output), model=sp.model,
             prompt_tokens=sp.prompt_tokens, completion_tokens=sp.completion_tokens,
             error_message=sp.error_message, started_at=started, completed_at=completed,
             duration_ms=duration, metadata_json=json.dumps(sp.metadata) if sp.metadata else None)
    s.estimated_cost = sp.estimated_cost if sp.estimated_cost is not None else estimate_cost(sp.model, sp.prompt_tokens, sp.completion_tokens)
    db.add(s); db.flush()
    if s.client_span_id:
        for child in db.query(Span).filter(Span.trace_id == trace.id,
                                           Span.parent_client_span_id == s.client_span_id,
                                           Span.parent_span_id.is_(None)).all():
            if child.id != s.id: child.parent_span_id = s.id
    _mirror_span_to_event(db, s)
    return s, True

def _trace_lifecycle_event(db, execution: Execution, event_type: str, name: str, output, status, ts, client_event_id=None):
    """Insert a lifecycle event (started/final_response/completed/failed) into
    the classic timeline, mirrored as a span. Idempotent by client_event_id."""
    if client_event_id and db.query(ExecutionEvent).filter(
            ExecutionEvent.execution_id == execution.id,
            ExecutionEvent.client_event_id == client_event_id).first():
        return
    ev = ExecutionEvent(execution_id=execution.id, event_type=event_type, name=name,
                        output=to_text(output) if event_type == "failed" else to_text(output) if output is not None else None,
                        timestamp=ts, status=status, client_event_id=client_event_id)
    db.add(ev); db.flush()
    _mirror_event_to_span(db, ev)

@app.post("/api/v1/ingest/traces", status_code=201)
def ingest_trace(body: TraceIn, request: Request, response: Response, db: Session = Depends(get_db)):
    _, project = get_ingest_auth(request, db)
    if body.client_trace_id:
        existing_trace = db.query(Trace).filter(Trace.project_id == project.id, Trace.client_trace_id == body.client_trace_id).first()
        if existing_trace:
            response.status_code = 200
            return {"trace_id": existing_trace.id, "execution_id": existing_trace.execution_id,
                    "agent_id": existing_trace.agent_id, "deduplicated": True}
    body_len = len(getattr(request, "_body", b"") or b"")
    enforce_creation_limits(db, project, new_bytes=body_len,
                            new_tokens=(body.prompt_tokens or 0) + (body.completion_tokens or 0))
    agent = resolve_agent(db, project, body.agent_id, body.agent_name, body.framework)
    started = parse_dt(body.started_at) or datetime.now(timezone.utc)
    completed = parse_dt(body.completed_at) if body.completed_at else (datetime.now(timezone.utc) if body.status != "running" else None)
    duration = body.duration_ms
    if duration is None and completed:
        duration = max(0, int((completed - started).total_seconds() * 1000))
    e = Execution(project_id=project.id, agent_id=agent.id if agent else None, status=body.status, ingest_bytes=body_len,
                  input=to_text(body.input), output=to_text(body.output), model=body.model,
                  prompt_tokens=body.prompt_tokens, completion_tokens=body.completion_tokens,
                  error=body.error, source="sdk", client_execution_id=body.client_trace_id,
                  metadata_json=json.dumps(body.metadata) if body.metadata else None,
                  started_at=started, completed_at=completed, duration_ms=duration)
    _apply_cost(e, body.model, body.prompt_tokens, body.completion_tokens, body.estimated_cost)
    db.add(e); db.flush()
    tr = Trace(project_id=project.id, agent_id=agent.id if agent else None, execution_id=e.id,
               client_trace_id=body.client_trace_id,
               name=body.name or (agent.name if agent else "Execution"), status=body.status,
               started_at=started, completed_at=completed, duration_ms=duration,
               metadata_json=json.dumps(body.metadata) if body.metadata else None)
    db.add(tr); db.flush()
    _trace_lifecycle_event(db, e, "started", "Execution started", None, "running", started,
                           client_event_id=f"trace-start:{body.client_trace_id}" if body.client_trace_id else None)
    for sp in (body.spans or []): _create_span(db, tr, sp)
    if body.status != "running" and completed:
        if e.output is not None:
            _trace_lifecycle_event(db, e, "final_response", "Final response", e.output, "success", completed,
                                   client_event_id=f"trace-final:{body.client_trace_id}" if body.client_trace_id else None)
        _trace_lifecycle_event(db, e, "completed" if body.status == "success" else "failed",
                               "Execution completed" if body.status == "success" else "Execution failed",
                               e.error if body.status == "failed" else None, body.status, completed,
                               client_event_id=f"trace-done:{body.client_trace_id}" if body.client_trace_id else None)
    db.commit(); db.refresh(tr); db.refresh(e)
    if e.status in ("success", "failed"):
        _evaluate_execution_alerts(db, e)
    return {"trace_id": tr.id, "execution_id": e.id, "agent_id": agent.id if agent else None}

@app.post("/api/v1/ingest/traces/{trace_id}/spans", status_code=201)
def ingest_span(trace_id: str, body: SpanIn, request: Request, response: Response, db: Session = Depends(get_db)):
    _, project = get_ingest_auth(request, db)
    tr = db.query(Trace).filter(Trace.id == trace_id, Trace.project_id == project.id).first()
    if not tr: raise HTTPException(404, "Trace not found for this API key's project.")
    s, created = _create_span(db, tr, body)
    if not created:
        db.commit(); response.status_code = 200; return span_out(s)
    if tr.completed_at is not None:
        db.rollback(); raise HTTPException(409, "Trace is already completed; new spans are not accepted.")
    db.commit(); db.refresh(s)
    return span_out(s)

@app.post("/api/v1/ingest/traces/{trace_id}/complete")
def complete_trace(trace_id: str, body: TraceCompleteIn, request: Request, db: Session = Depends(get_db)):
    _, project = get_ingest_auth(request, db)
    tr = db.query(Trace).filter(Trace.id == trace_id, Trace.project_id == project.id).first()
    if not tr: raise HTTPException(404, "Trace not found for this API key's project.")
    e = db.query(Execution).filter(Execution.id == tr.execution_id).first() if tr.execution_id else None
    if not e: raise HTTPException(404, "Trace has no execution.")
    if e.completed_at is not None:
        raise HTTPException(409, "Execution is already completed; a second complete call is rejected.")
    for sp in (body.spans or []): _create_span(db, tr, sp)
    _started = e.started_at if e.started_at.tzinfo else e.started_at.replace(tzinfo=timezone.utc)
    completed_at = parse_dt(body.completed_at) or datetime.now(timezone.utc)
    if completed_at < _started: raise HTTPException(422, "completed_at must not be before started_at.")
    e.status = body.status
    if body.output is not None: e.output = to_text(body.output)
    if body.error is not None: e.error = body.error
    if body.model: e.model = body.model
    if body.prompt_tokens is not None: e.prompt_tokens = body.prompt_tokens
    if body.completion_tokens is not None: e.completion_tokens = body.completion_tokens
    e.completed_at = completed_at
    e.duration_ms = body.duration_ms if body.duration_ms is not None else int((completed_at - _started).total_seconds() * 1000)
    e.estimated_cost = body.estimated_cost if body.estimated_cost is not None else estimate_cost(e.model, e.prompt_tokens, e.completion_tokens)
    if e.agent_id:
        a = db.query(Agent).filter(Agent.id == e.agent_id).first()
        if a: a.last_seen_at = datetime.now(timezone.utc)
    if body.output is not None:
        _trace_lifecycle_event(db, e, "final_response", "Final response", e.output, "success", completed_at,
                               client_event_id=f"trace-final:{e.client_execution_id}" if e.client_execution_id else None)
    _trace_lifecycle_event(db, e, "completed" if body.status == "success" else "failed",
                           "Execution completed" if body.status == "success" else "Execution failed",
                           e.error if body.status == "failed" else None, body.status, completed_at,
                           client_event_id=f"trace-done:{e.client_execution_id}" if e.client_execution_id else None)
    _sync_trace(db, e); _backfill_execution_usage(db, e)
    db.commit(); db.refresh(e)
    _evaluate_execution_alerts(db, e)
    return {"trace": trace_out(tr), "execution": exec_out(e)}

# ---------- Phase 3: OpenTelemetry-compatible ingestion (OTLP/JSON subset) ----------
# Supported subset (documented honestly in docs/INTEGRATIONS.md):
#   POST /api/v1/ingest/otlp/traces  {"resourceSpans":[{"resource":{"attributes":[...]},
#     "scopeSpans":[{"scope":{"name":...},"spans":[{traceId, spanId, parentSpanId, name,
#     kind, startTimeUnixNano, endTimeUnixNano, attributes, status:{code,message}, events}]}]}]}
# Attribute values use the OTLP JSON encoding ({stringValue}|{intValue}|{doubleValue}|{boolValue}|{arrayValue}).
# Traces are grouped by traceId; spans dedupe by spanId; agent comes from the
# `agentops.agent_id` resource attribute or `service.name` (auto-registered).

_OTLP_MAX_SPANS = 1000
_OTLP_MODEL_KEYS = ("model", "gen_ai.response.model", "gen_ai.request.model", "llm.model_name", "openai.model")
_OTLP_PROMPT_KEYS = ("prompt_tokens", "gen_ai.usage.input_tokens", "llm.token_count.prompt", "input_tokens")
_OTLP_COMPLETION_KEYS = ("completion_tokens", "gen_ai.usage.output_tokens", "llm.token_count.completion", "output_tokens")
_OTLP_INPUT_KEYS = ("agentops.input", "input", "gen_ai.prompt")
_OTLP_OUTPUT_KEYS = ("agentops.output", "output", "gen_ai.completion.0.text")

def _otlp_value(v):
    if not isinstance(v, dict):
        return v
    if "stringValue" in v: return v["stringValue"]
    if "boolValue" in v: return bool(v["boolValue"])
    if "intValue" in v:
        try: return int(v["intValue"])
        except (TypeError, ValueError): return None
    if "doubleValue" in v:
        try: return float(v["doubleValue"])
        except (TypeError, ValueError): return None
    if "arrayValue" in v:
        return [_otlp_value(x) for x in ((v["arrayValue"] or {}).get("values") or [])]
    if "kvlistValue" in v:
        return _otlp_attrs((v["kvlistValue"] or {}).get("values") or [])
    return None

def _otlp_attrs(attrs):
    out = {}
    if not isinstance(attrs, list):
        return out
    for a in attrs:
        if isinstance(a, dict) and isinstance(a.get("key"), str):
            val = _otlp_value(a.get("value"))
            if val is not None:
                out[a["key"]] = val
    return out

def _otlp_time(nano):
    try:
        return datetime.fromtimestamp(int(nano) // 1000 / 1_000_000, tz=timezone.utc)
    except (TypeError, ValueError, OSError, OverflowError):
        return None

def _otlp_first(attrs, keys):
    for k in keys:
        if attrs.get(k) is not None:
            return attrs[k]
    return None

def _otlp_int(v):
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None

def _otlp_span_type(kind, attrs):
    if any(k.startswith("gen_ai.") or k.startswith("llm.") or k in ("model", "openai.model") for k in attrs):
        return "llm"
    if any(k.startswith("http.") or k.startswith("db.") for k in attrs):
        return "http"
    return {2: "http", 3: "http"}.get(kind, "custom")

@app.post("/api/v1/ingest/otlp/traces")
async def ingest_otlp_traces(request: Request, db: Session = Depends(get_db)):
    _, project = get_ingest_auth(request, db)
    try:
        payload = json.loads(request._body) if getattr(request, "_body", None) else await request.json()
    except Exception:
        raise HTTPException(422, "OpenTelemetry payload must be valid OTLP/JSON.")
    if not isinstance(payload, dict) or not isinstance(payload.get("resourceSpans"), list) or not payload["resourceSpans"]:
        raise HTTPException(422, "OTLP payload must contain a non-empty 'resourceSpans' array.")
    # Flatten + validate first (fail the whole request atomically on bad input).
    flat = []
    for rs in payload["resourceSpans"]:
        if not isinstance(rs, dict):
            raise HTTPException(422, "Each resourceSpans entry must be an object.")
        resource_attrs = _otlp_attrs((rs.get("resource") or {}).get("attributes"))
        scope_spans = rs.get("scopeSpans") or []
        if not isinstance(scope_spans, list):
            raise HTTPException(422, "'scopeSpans' must be an array.")
        for ss in scope_spans:
            if not isinstance(ss, dict):
                raise HTTPException(422, "Each scopeSpans entry must be an object.")
            scope_name = ((ss.get("scope") or {}).get("name") or "") if isinstance(ss.get("scope"), dict) else ""
            for sp in (ss.get("spans") or []):
                if not isinstance(sp, dict):
                    raise HTTPException(422, "Each span must be an object.")
                tid, sid = sp.get("traceId"), sp.get("spanId")
                if not isinstance(tid, str) or not re.fullmatch(r"[0-9a-fA-F]{32}", tid):
                    raise HTTPException(422, "Span 'traceId' must be 32 hex characters.")
                if not isinstance(sid, str) or not re.fullmatch(r"[0-9a-fA-F]{16}", sid):
                    raise HTTPException(422, "Span 'spanId' must be 16 hex characters.")
                if not sp.get("name") or not isinstance(sp.get("name"), str):
                    raise HTTPException(422, "Span 'name' is required.")
                pid = sp.get("parentSpanId") or None
                if pid is not None and (not isinstance(pid, str) or not re.fullmatch(r"[0-9a-fA-F]{16}", pid)):
                    raise HTTPException(422, "Span 'parentSpanId' must be 16 hex characters when present.")
                flat.append((resource_attrs, scope_name, sp))
                if len(flat) > _OTLP_MAX_SPANS:
                    raise HTTPException(422, f"Too many spans in one request (max {_OTLP_MAX_SPANS}).")
    if not flat:
        raise HTTPException(422, "OTLP payload contained no spans.")
    # Group by trace, preserving first-seen order.
    by_trace = {}
    for resource_attrs, scope_name, sp in flat:
        by_trace.setdefault(sp["traceId"].lower(), []).append((resource_attrs, scope_name, sp))
    # Phase 4 limits: count only traces that would be newly created
    # (exact replays are deduplicated and never blocked or double-counted).
    new_trace_ids = [tid for tid in by_trace if not db.query(Trace).filter(
        Trace.project_id == project.id, Trace.client_trace_id == tid).first()]
    body_len = len(getattr(request, "_body", b"") or b"")
    if new_trace_ids:
        enforce_creation_limits(db, project, new_bytes=body_len, new_executions=len(new_trace_ids))
    traces_created, spans_created, spans_duplicate, trace_ids = 0, 0, 0, []
    executions_to_evaluate = []
    for client_trace_id, items in by_trace.items():
        resource_attrs = items[0][0]
        agent_id_attr = resource_attrs.get("agentops.agent_id")
        agent_name = resource_attrs.get("service.name") or items[0][1] or "OpenTelemetry Agent"
        framework = resource_attrs.get("agentops.framework") or "opentelemetry"
        tr = db.query(Trace).filter(Trace.project_id == project.id, Trace.client_trace_id == client_trace_id).first()
        if not tr:
            # agentops.agent_id only wins when it names an agent in THIS project
            # (cross-project ids must never leak); otherwise fall back to service.name.
            valid_agent_id = None
            if isinstance(agent_id_attr, str) and db.query(Agent).filter(Agent.id == agent_id_attr, Agent.project_id == project.id).first():
                valid_agent_id = agent_id_attr
            agent = resolve_agent(db, project, valid_agent_id,
                                  None if valid_agent_id else str(agent_name)[:160], str(framework)[:80])
            started = min((_otlp_time(sp.get("startTimeUnixNano")) for _, _, sp in items if _otlp_time(sp.get("startTimeUnixNano"))), default=datetime.now(timezone.utc))
            root = next((sp for _, _, sp in sorted(items, key=lambda it: it[2].get("startTimeUnixNano") or "0") if not sp.get("parentSpanId")), None)
            root_attrs = _otlp_attrs(root.get("attributes")) if root else {}
            e = Execution(project_id=project.id, agent_id=agent.id if agent else None, status="running",
                          ingest_bytes=body_len // max(1, len(new_trace_ids)),
                          input=to_text(_otlp_first(root_attrs, _OTLP_INPUT_KEYS)),
                          output=to_text(_otlp_first(root_attrs, _OTLP_OUTPUT_KEYS)),
                          model=_otlp_first(root_attrs, _OTLP_MODEL_KEYS), source="opentelemetry",
                          client_execution_id=client_trace_id, started_at=started,
                          metadata_json=json.dumps({"resource": resource_attrs, "scope": items[0][1] or None}))
            db.add(e); db.flush()
            tr = Trace(project_id=project.id, agent_id=agent.id if agent else None, execution_id=e.id,
                       client_trace_id=client_trace_id,
                       name=(root or {}).get("name") or str(agent_name), status="running",
                       started_at=started, metadata_json=json.dumps({"resource": resource_attrs, "scope": items[0][1] or None}))
            db.add(tr); db.flush()
            traces_created += 1
            _trace_lifecycle_event(db, e, "started", "Execution started", None, "running", started,
                                   client_event_id=f"trace-start:{client_trace_id}")
        trace_ids.append(tr.id)
        e = db.query(Execution).filter(Execution.id == tr.execution_id).first()
        ends = []
        any_failed = False
        for _, _, sp in sorted(items, key=lambda it: it[2].get("startTimeUnixNano") or "0"):
            attrs = _otlp_attrs(sp.get("attributes"))
            start = _otlp_time(sp.get("startTimeUnixNano")) or tr.started_at
            end = _otlp_time(sp.get("endTimeUnixNano"))
            if end: ends.append(end)
            status_obj = sp.get("status") if isinstance(sp.get("status"), dict) else {}
            exc_msgs = []
            for ev in (sp.get("events") or []):
                if isinstance(ev, dict) and ev.get("name") == "exception":
                    ev_attrs = _otlp_attrs(ev.get("attributes"))
                    exc_msgs.append(str(ev_attrs.get("exception.message") or ev_attrs.get("message") or "exception"))
            failed = status_obj.get("code") == 2 or bool(exc_msgs)
            any_failed = any_failed or failed
            meta = {k: v for k, v in attrs.items()}
            meta["resource"] = resource_attrs
            span_in = SpanIn(
                client_span_id=sp["spanId"].lower(),
                parent_client_span_id=(sp.get("parentSpanId") or "").lower() or None,
                span_type=_otlp_span_type(sp.get("kind") if isinstance(sp.get("kind"), int) else None, attrs),
                name=sp["name"][:300],
                status="failed" if failed else ("success" if end else "running"),
                input=_otlp_first(attrs, _OTLP_INPUT_KEYS),
                output=_otlp_first(attrs, _OTLP_OUTPUT_KEYS),
                model=str(_otlp_first(attrs, _OTLP_MODEL_KEYS))[:120] if _otlp_first(attrs, _OTLP_MODEL_KEYS) is not None else None,
                prompt_tokens=_otlp_int(_otlp_first(attrs, _OTLP_PROMPT_KEYS)),
                completion_tokens=_otlp_int(_otlp_first(attrs, _OTLP_COMPLETION_KEYS)),
                error_message=(status_obj.get("message") or (exc_msgs[0] if exc_msgs else None)) if failed else None,
                started_at=start.isoformat(), completed_at=end.isoformat() if end else None,
                metadata=meta or None,
            )
            _, created = _create_span(db, tr, span_in)
            if created: spans_created += 1
            else: spans_duplicate += 1
        # Finalize the trace once we have end times (idempotent on replay).
        if e and not e.completed_at and ends:
            final_status = "failed" if any_failed else "success"
            e.status = final_status
            e.completed_at = max(ends)
            if e.started_at.tzinfo is None: e.started_at = e.started_at.replace(tzinfo=timezone.utc)
            e.duration_ms = max(0, int((e.completed_at - e.started_at).total_seconds() * 1000))
            if final_status == "failed" and not e.error:
                e.error = "OpenTelemetry span reported an error."
            if final_status == "failed":
                _trace_lifecycle_event(db, e, "failed", "Execution failed", e.error, "failed", e.completed_at,
                                       client_event_id=f"trace-done:{client_trace_id}")
            else:
                _trace_lifecycle_event(db, e, "completed", "Execution completed", None, "success", e.completed_at,
                                       client_event_id=f"trace-done:{client_trace_id}")
            _sync_trace(db, e); _backfill_execution_usage(db, e)
            if e.agent_id:
                a = db.query(Agent).filter(Agent.id == e.agent_id).first()
                if a: a.last_seen_at = datetime.now(timezone.utc)
            executions_to_evaluate.append(e.id)
    db.commit()
    for eid in executions_to_evaluate:
        ex = db.query(Execution).filter(Execution.id == eid).first()
        if ex: _evaluate_execution_alerts(db, ex)
    return {"traces_created": traces_created, "spans_created": spans_created,
            "spans_duplicate": spans_duplicate, "trace_ids": trace_ids}

# ---------- Phase 4: billing (Stripe-backed; unconfigured => honest 503) ----------
from .stripe_client import StripeClient, StripeError, verify_webhook_signature

def _stripe_client() -> StripeClient:
    return StripeClient(STRIPE_SECRET_KEY)

def _billing_org(db: Session, user: Profile, org_id: Optional[str] = None):
    if org_id:
        return require_org(db, user, org_id)
    org = _personal_org(db, user)
    return org, org_role(db, user, org.id)

def _subscription_out(sub: Subscription):
    return {"plan": sub.plan, "status": sub.status,
            "stripe_customer_configured": bool(sub.stripe_customer_id),
            "stripe_subscription_configured": bool(sub.stripe_subscription_id),
            "current_period_start": iso(sub.current_period_start),
            "current_period_end": iso(sub.current_period_end),
            "cancel_at_period_end": bool(sub.cancel_at_period_end)}

def _usage_out(usage, sub: Subscription):
    limits = plan_limits(sub.plan)
    metrics = {}
    for m in ("executions", "traces", "spans", "tokens", "ingest_bytes", "api_requests"):
        used = usage[m]
        metrics[m] = {"used": used, "limit": limits.get(m),
                      "remaining": max(0, limits[m] - used) if limits.get(m) is not None else None,
                      "at_or_over_limit": limits.get(m) is not None and used >= limits[m],
                      "near_limit": limits.get(m) is not None and limits[m] > 0 and used >= 0.8 * limits[m]}
    return {"metrics": metrics, "tokens_reported": usage["tokens_reported"],
            "period_start": iso(usage["period_start"]), "period_end": iso(usage["period_end"])}

@app.get("/api/v1/billing/plans")
def billing_plans(user: Profile = Depends(get_current_user)):
    return {
        "billing_configured": stripe_configured(),
        "webhook_configured": bool(STRIPE_WEBHOOK_SECRET),
        "usage_policy": USAGE_LIMIT_POLICY,
        "grace_percent": USAGE_GRACE_PERCENT,
        "plans": {
            name: {"limits": plan_limits(name),
                   "checkout_available": bool(stripe_configured() and stripe_price_for(name))}
            for name in PLAN_NAMES
        },
        "note": "Limits are configurable (PLANS_JSON). Prices are set in Stripe, never hardcoded here.",
    }

@app.get("/api/v1/billing/subscription")
def billing_subscription(organization_id: Optional[str] = None, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    org, role = _billing_org(db, user, organization_id)
    usage = org_usage(db, org)
    sub = usage["subscription"]
    return {
        "organization": _org_out(db, org, role),
        "subscription": _subscription_out(sub),
        "plan_limits": plan_limits(sub.plan),
        "usage": _usage_out(usage, sub),
        "billing_configured": stripe_configured(),
        "checkout_available": {name: bool(stripe_configured() and stripe_price_for(name)) for name in ("pro", "team")},
        "manage_available": bool(stripe_configured() and sub.stripe_customer_id),
    }

class CheckoutIn(BaseModel):
    plan: str = Field(..., pattern=r"^(pro|team)$")
    organization_id: Optional[str] = None

class PortalIn(BaseModel):
    organization_id: Optional[str] = None

def _frontend_url(path: str, env_value: str) -> str:
    if env_value:
        return env_value
    base = (FRONTEND_ORIGINS[0] if FRONTEND_ORIGINS else "http://localhost:3000").rstrip("/")
    return base + path

@app.post("/api/v1/billing/checkout")
def billing_checkout(body: CheckoutIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    org, _ = _billing_org(db, user, body.organization_id)
    # Checkout modifies billing: owner/admin only (member role is read-only billing).
    _, role = _billing_org(db, user, body.organization_id)
    if role == "member":
        raise HTTPException(403, "Only organization owners/admins can change the plan.")
    price_id = stripe_price_for(body.plan)
    if not stripe_configured() or not price_id:
        raise HTTPException(503, {"code": "billing_not_configured",
                                  "message": "Online billing is not configured on this instance yet (no Stripe keys/prices set). Your current plan stays in effect."})
    sub = _ensure_subscription(db, org); db.flush()
    try:
        session = _stripe_client().create_checkout_session(
            price_id=price_id,
            success_url=_frontend_url("/billing?checkout=success", STRIPE_SUCCESS_URL),
            cancel_url=_frontend_url("/billing?checkout=canceled", STRIPE_CANCEL_URL),
            organization_id=org.id,
            customer_id=sub.stripe_customer_id or None,
        )
    except StripeError as e:
        raise HTTPException(502, f"Payment provider error: {e}")
    # NOTE: nothing is marked paid here. Subscription state changes only
    # when a verified Stripe webhook arrives.
    return {"checkout_url": session.get("url"), "session_id": session.get("id")}

@app.post("/api/v1/billing/portal")
def billing_portal(body: PortalIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    org, role = _billing_org(db, user, body.organization_id)
    if role == "member":
        raise HTTPException(403, "Only organization owners/admins can manage billing.")
    if not stripe_configured():
        raise HTTPException(503, {"code": "billing_not_configured",
                                  "message": "Online billing is not configured on this instance yet."})
    sub = _ensure_subscription(db, org)
    if not sub.stripe_customer_id:
        raise HTTPException(400, "No Stripe billing customer exists for this organization yet. Start a checkout first.")
    try:
        session = _stripe_client().create_billing_portal_session(
            customer_id=sub.stripe_customer_id,
            return_url=_frontend_url("/billing", STRIPE_PORTAL_RETURN_URL),
        )
    except StripeError as e:
        raise HTTPException(502, f"Payment provider error: {e}")
    return {"portal_url": session.get("url")}

def _plan_from_price(price_id: Optional[str], current: str) -> str:
    if price_id and price_id == STRIPE_PRICE_PRO: return "pro"
    if price_id and price_id == STRIPE_PRICE_TEAM: return "team"
    return current

def _sync_subscription(db: Session, obj: dict, org_hint: Optional[str] = None):
    """Upsert our Subscription from a Stripe subscription/checkout object.
    Only called with administratively verified webhook data."""
    if not isinstance(obj, dict):
        return None
    stripe_sub_id = obj.get("id") if obj.get("object") == "subscription" else None
    sub = None
    if stripe_sub_id:
        sub = db.query(Subscription).filter(Subscription.stripe_subscription_id == stripe_sub_id).first()
    metadata = obj.get("metadata") or {}
    org_id = org_hint or metadata.get("organization_id")
    if not sub and org_id:
        org = db.query(Organization).filter(Organization.id == org_id).first()
        if org:
            sub = _ensure_subscription(db, org)
    if not sub:
        cust = obj.get("customer")
        if cust:
            sub = db.query(Subscription).filter(Subscription.stripe_customer_id == cust).first()
    if not sub:
        return None
    if obj.get("object") == "subscription":
        sub.stripe_subscription_id = stripe_sub_id
        customer = obj.get("customer")
        sub.stripe_customer_id = customer if isinstance(customer, str) else sub.stripe_customer_id
        status_map = {"active": "active", "trialing": "trialing", "past_due": "past_due",
                      "unpaid": "past_due", "canceled": "canceled", "incomplete": "incomplete",
                      "incomplete_expired": "canceled", "paused": "past_due"}
        sub.status = status_map.get(obj.get("status"), sub.status)
        price_id = None
        items = ((obj.get("items") or {}).get("data") or [])
        if items:
            price_id = ((items[0].get("price") or {}).get("id"))
        if sub.status == "canceled":
            sub.plan = "free"
        else:
            sub.plan = _plan_from_price(price_id, sub.plan)
        def _ts(v):
            try: return datetime.fromtimestamp(int(v), tz=timezone.utc) if v else None
            except (TypeError, ValueError, OSError): return None
        sub.current_period_start = _ts(obj.get("current_period_start")) or sub.current_period_start
        sub.current_period_end = _ts(obj.get("current_period_end")) or sub.current_period_end
        sub.cancel_at_period_end = bool(obj.get("cancel_at_period_end"))
    else:
        # checkout.session.completed: attach IDs only; status/plan wait for
        # the subscription webhook (a redirect/session alone proves nothing).
        if stripe_sub_id: sub.stripe_subscription_id = stripe_sub_id
        cust = obj.get("customer")
        if isinstance(cust, str): sub.stripe_customer_id = cust
    sub.updated_at = datetime.now(timezone.utc)
    db.flush()
    return sub

@app.post("/api/v1/billing/webhook")
async def billing_webhook(request: Request, db: Session = Depends(get_db)):
    if not STRIPE_WEBHOOK_SECRET:
        raise HTTPException(503, {"code": "billing_not_configured", "message": "Webhook secret is not configured on this instance."})
    payload = getattr(request, "_body", None)
    if payload is None:
        payload = await request.body()
    if not verify_webhook_signature(payload, request.headers.get("stripe-signature", ""), STRIPE_WEBHOOK_SECRET):
        raise HTTPException(400, "Invalid webhook signature.")
    try:
        event = json.loads(payload)
    except Exception:
        raise HTTPException(400, "Invalid webhook payload.")
    event_id = event.get("id")
    if not event_id:
        raise HTTPException(400, "Webhook event is missing an id.")
    # Idempotency: the ledger row is the dedupe key (unique constraint).
    if db.query(StripeEvent).filter(StripeEvent.stripe_event_id == event_id).first():
        return {"received": True, "duplicate": True}
    db.add(StripeEvent(stripe_event_id=event_id, event_type=event.get("type") or "unknown"))
    obj = (event.get("data") or {}).get("object") or {}
    etype = event.get("type") or ""
    try:
        if etype.startswith("customer.subscription."):
            _sync_subscription(db, obj)
        elif etype == "checkout.session.completed":
            org_hint = ((obj.get("metadata") or {}).get("organization_id")
                        or (((obj.get("subscription") or {}).get("metadata") or {}).get("organization_id")
                            if isinstance(obj.get("subscription"), dict) else None))
            sub_obj = obj.get("subscription") if isinstance(obj.get("subscription"), dict) else {"object": "checkout_session", "customer": obj.get("customer"), "metadata": obj.get("metadata") or {}}
            if isinstance(obj.get("subscription"), str):
                sub_obj["id"] = obj["subscription"]
            _sync_subscription(db, sub_obj, org_hint=org_hint)
        elif etype == "invoice.payment_failed":
            sid = obj.get("subscription")
            if isinstance(sid, str):
                sub = db.query(Subscription).filter(Subscription.stripe_subscription_id == sid).first()
                if sub:
                    sub.status = "past_due"; sub.updated_at = datetime.now(timezone.utc)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"received": True}

# ---------- Phase 2: trace reads (dashboard auth) ----------
def _trace_summary(db, t: Trace):
    spans = db.query(Span).filter(Span.trace_id == t.id).all()
    token_rows = [s for s in spans if s.prompt_tokens is not None or s.completion_tokens is not None]
    costs = [s.estimated_cost for s in spans if s.estimated_cost is not None]
    agent = db.query(Agent).filter(Agent.id == t.agent_id).first() if t.agent_id else None
    o = trace_out(t)
    o.update({"agent_name": agent.name if agent else None, "span_count": len(spans),
              "llm_spans": sum(1 for s in spans if s.span_type == "llm"),
              "tool_spans": sum(1 for s in spans if s.span_type == "tool"),
              "failed_spans": sum(1 for s in spans if s.status == "failed"),
              "total_tokens": sum((s.prompt_tokens or 0) + (s.completion_tokens or 0) for s in token_rows) if token_rows else None,
              "estimated_cost": round(sum(costs), 6) if costs else None})
    return o

@app.get("/api/v1/traces")
def list_traces(project_id: Optional[str] = None, agent_id: Optional[str] = None, status: Optional[str] = None,
                q: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None,
                limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    query = db.query(Trace)
    if project_id:
        require_project(db, user, project_id); query = query.filter(Trace.project_id == project_id)
    else:
        query = query.filter(Trace.project_id.in_(user_project_ids(db, user)))
    if agent_id: query = query.filter(Trace.agent_id == agent_id)
    if status: query = query.filter(Trace.status == status)
    if date_from: query = query.filter(Trace.started_at >= parse_dt(date_from))
    if date_to: query = query.filter(Trace.started_at <= parse_dt(date_to))
    if q:
        like = f"%{q}%"
        agent_ids = [a.id for a in db.query(Agent).filter(Agent.name.ilike(like)).all()]
        conds = [Trace.id.ilike(like), Trace.client_trace_id.ilike(like), Trace.name.ilike(like), Trace.execution_id.ilike(like)]
        if agent_ids: conds.append(Trace.agent_id.in_(agent_ids))
        query = query.filter(or_(*conds))
    total = query.count()
    rows = query.order_by(desc(Trace.started_at)).offset(offset).limit(limit).all()
    return {"items": [_trace_summary(db, t) for t in rows], "total": total, "limit": limit, "offset": offset}

@app.get("/api/v1/traces/{trace_id}")
def get_trace(trace_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    t = db.query(Trace).filter(Trace.id == trace_id).first()
    if not t:
        t = db.query(Trace).filter(Trace.client_trace_id == trace_id).first()  # SDK client trace ids also resolve
    if not t or t.project_id not in user_project_ids(db, user): raise HTTPException(404, "Trace not found.")
    o = _trace_summary(db, t)
    e = db.query(Execution).filter(Execution.id == t.execution_id).first() if t.execution_id else None
    o["execution"] = exec_out(e) if e else None
    spans = sorted(t.spans, key=lambda s: s.started_at)
    by_id = {s.id: s for s in spans}; by_client = {s.client_span_id: s for s in spans if s.client_span_id}
    def depth_of(s, seen=None):
        seen = seen or set()
        parent = by_id.get(s.parent_span_id) if s.parent_span_id else by_client.get(s.parent_client_span_id or "")
        if not parent or parent.id in seen: return 0
        seen.add(parent.id)
        return 1 + depth_of(parent, seen)
    span_list = []
    for s in spans:
        so = span_out(s); so["parent_client_span_id"] = s.parent_client_span_id; so["depth"] = depth_of(s)
        span_list.append(so)
    o["spans"] = span_list
    return o

@app.get("/api/v1/spans/{span_id}")
def get_span(span_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    s = db.query(Span).filter(Span.id == span_id).first()
    if not s:
        s = db.query(Span).filter(Span.client_span_id == span_id).first()
    if not s or s.project_id not in user_project_ids(db, user): raise HTTPException(404, "Span not found.")
    o = span_out(s); o["parent_client_span_id"] = s.parent_client_span_id
    tr = db.query(Trace).filter(Trace.id == s.trace_id).first()
    o["trace"] = _trace_summary(db, tr) if tr else None
    return o

# ---------- Phase 2: per-agent analytics & comparison ----------
def _owned_agent(db, user: Profile, agent_id: str) -> Agent:
    a = db.query(Agent).filter(Agent.id == agent_id).first()
    if not a or a.project_id not in user_project_ids(db, user): raise HTTPException(404, "Agent not found.")
    return a

def _range_from_days(days: int, date_from: Optional[str], date_to: Optional[str]):
    if date_from or date_to:
        return parse_dt(date_from), (parse_dt(date_to) or datetime.now(timezone.utc))
    now = datetime.now(timezone.utc)
    return now - timedelta(days=days), now

def _daily_series(rows, start, end):
    """Daily buckets between start/end inclusive (by UTC date of started_at)."""
    start_day = (start.date() if start.tzinfo else start.replace(tzinfo=timezone.utc).date())
    end_day = (end.date() if end.tzinfo else end.replace(tzinfo=timezone.utc).date())
    buckets = {}
    d = start_day
    while d <= end_day:
        buckets[d.isoformat()] = {"date": d.isoformat(), "total": 0, "success": 0, "failed": 0, "_dur": [], "tokens": 0, "cost": 0.0, "_tok": False, "_cost": False}
        d += timedelta(days=1)
    for r in rows:
        day = (r.started_at.date() if r.started_at.tzinfo else r.started_at.replace(tzinfo=timezone.utc).date()).isoformat()
        if day not in buckets: continue
        b = buckets[day]; b["total"] += 1
        if r.status == "success": b["success"] += 1
        if r.status == "failed": b["failed"] += 1
        if r.duration_ms is not None: b["_dur"].append(r.duration_ms)
        if r.prompt_tokens is not None or r.completion_tokens is not None:
            b["tokens"] += (r.prompt_tokens or 0) + (r.completion_tokens or 0); b["_tok"] = True
        if r.estimated_cost is not None: b["cost"] += r.estimated_cost; b["_cost"] = True
    return [{"date": buckets[k]["date"], "total": buckets[k]["total"], "success": buckets[k]["success"], "failed": buckets[k]["failed"],
             "avg_duration_ms": round(sum(buckets[k]["_dur"]) / len(buckets[k]["_dur"])) if buckets[k]["_dur"] else None,
             "tokens": buckets[k]["tokens"] if buckets[k]["_tok"] else None,
             "cost": round(buckets[k]["cost"], 6) if buckets[k]["_cost"] else None} for k in sorted(buckets)]

@app.get("/api/v1/agents/{agent_id}/analytics")
def agent_analytics(agent_id: str, days: int = Query(14, ge=1, le=90), date_from: Optional[str] = None, date_to: Optional[str] = None,
                    user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    a = _owned_agent(db, user, agent_id)
    start, end = _range_from_days(days, date_from, date_to)
    stats = agent_stats(db, a.id, start, end)
    rows = db.query(Execution).filter(Execution.agent_id == a.id, Execution.started_at >= start, Execution.started_at <= end).order_by(Execution.started_at).all()
    models: dict = {}
    for r in rows:
        key = r.model or "Unavailable"
        m = models.setdefault(key, {"model": key, "executions": 0, "tokens": 0, "cost": 0.0, "_tok": False, "_cost": False})
        m["executions"] += 1
        if r.prompt_tokens is not None or r.completion_tokens is not None:
            m["tokens"] += (r.prompt_tokens or 0) + (r.completion_tokens or 0); m["_tok"] = True
        if r.estimated_cost is not None: m["cost"] += r.estimated_cost; m["_cost"] = True
    model_list = [{"model": m["model"], "executions": m["executions"],
                   "tokens": m["tokens"] if m["_tok"] else None,
                   "estimated_cost": round(m["cost"], 6) if m["_cost"] else None} for m in models.values()]
    recent_desc = sorted(rows, key=lambda r: r.started_at, reverse=True)
    return {"agent": agent_out(db, a), "period": {"from": iso(start), "to": iso(end), "days": days},
            "stats": stats, "series": _daily_series(rows, start, end),
            "models": sorted(model_list, key=lambda m: -m["executions"]),
            "recent_errors": [exec_out(r) for r in recent_desc if r.status == "failed"][:5],
            "recent_executions": [exec_out(r) for r in recent_desc[:10]]}

@app.get("/api/v1/analytics/agents/compare")
def compare_agents(agent_ids: str = Query(..., min_length=1), days: int = Query(14, ge=1, le=90),
                   date_from: Optional[str] = None, date_to: Optional[str] = None,
                   user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    ids = [x.strip() for x in agent_ids.split(",") if x.strip()]
    if not ids or len(ids) > 10: raise HTTPException(422, "Provide between 1 and 10 agent_ids.")
    if len(set(ids)) != len(ids): ids = list(dict.fromkeys(ids))
    start, end = _range_from_days(days, date_from, date_to)
    items = []
    for aid in ids:
        a = _owned_agent(db, user, aid)  # 404 if any agent is unknown or not owned
        items.append({"agent": agent_out(db, a), "stats": agent_stats(db, a.id, start, end)})
    return {"period": {"from": iso(start), "to": iso(end), "days": days}, "items": items,
            "note": "Token and cost values are null (Unavailable) for agents/periods without reported usage or configured pricing; they are never estimated from other agents."}

# ---------- Phase 2: alerts & notifications ----------
class AlertRuleIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    condition_type: str = Field(..., pattern=r"^(execution_failure|consecutive_failures|duration_above|cost_above|tokens_above|agent_inactivity)$")
    threshold_value: Optional[float] = Field(None, ge=0)
    threshold_count: Optional[int] = Field(None, ge=1, le=1000)
    agent_id: Optional[str] = None
    severity: str = Field("warning", pattern=r"^(info|warning|critical)$")
    enabled: bool = True
    cooldown_minutes: int = Field(60, ge=0, le=10080)
    email_enabled: bool = False

class AlertRulePatch(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=160)
    condition_type: Optional[str] = Field(None, pattern=r"^(execution_failure|consecutive_failures|duration_above|cost_above|tokens_above|agent_inactivity)$")
    threshold_value: Optional[float] = Field(None, ge=0)
    threshold_count: Optional[int] = Field(None, ge=1, le=1000)
    agent_id: Optional[str] = None
    severity: Optional[str] = Field(None, pattern=r"^(info|warning|critical)$")
    enabled: Optional[bool] = None
    cooldown_minutes: Optional[int] = Field(None, ge=0, le=10080)
    email_enabled: Optional[bool] = None

class NotificationPrefsIn(BaseModel):
    email_enabled: bool = False
    email_address: Optional[str] = Field(None, max_length=320)

class AlertReadIn(BaseModel):
    read: bool = True

def _validate_rule_fields(condition_type, threshold_value, threshold_count):
    if condition_type in ("duration_above", "cost_above", "tokens_above", "agent_inactivity"):
        if threshold_value is None or threshold_value <= 0:
            raise HTTPException(422, f"threshold_value is required and must be > 0 for {condition_type} (duration_above: milliseconds; cost_above: USD; tokens_above: tokens; agent_inactivity: hours).")
    if condition_type == "consecutive_failures" and (threshold_count is None or threshold_count < 1):
        raise HTTPException(422, "threshold_count (>= 1) is required for consecutive_failures.")

def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)

def rule_out(r: AlertRule):
    return {"id": r.id, "project_id": r.project_id, "name": r.name, "condition_type": r.condition_type,
            "threshold_value": r.threshold_value, "threshold_count": r.threshold_count, "agent_id": r.agent_id,
            "severity": r.severity, "enabled": r.enabled, "cooldown_minutes": r.cooldown_minutes,
            "email_enabled": r.email_enabled, "created_at": iso(r.created_at), "updated_at": iso(r.updated_at)}

def alert_out(db, al: Alert):
    agent = db.query(Agent).filter(Agent.id == al.agent_id).first() if al.agent_id else None
    return {"id": al.id, "project_id": al.project_id, "rule_id": al.rule_id, "agent_id": al.agent_id,
            "agent_name": agent.name if agent else None, "execution_id": al.execution_id,
            "title": al.title, "description": al.description, "severity": al.severity,
            "is_read": al.is_read, "read": al.is_read, "email_status": al.email_status,
            "created_at": iso(al.created_at)}

def _owned_rule(db, user: Profile, rule_id: str) -> AlertRule:
    r = db.query(AlertRule).filter(AlertRule.id == rule_id).first()
    if not r or r.project_id not in user_project_ids(db, user): raise HTTPException(404, "Alert rule not found.")
    return r

@app.post("/api/v1/projects/{project_id}/alert-rules", status_code=201)
def create_alert_rule(project_id: str, body: AlertRuleIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    require_project(db, user, project_id)
    _validate_rule_fields(body.condition_type, body.threshold_value, body.threshold_count)
    if body.agent_id:
        _owned_agent(db, user, body.agent_id)
        ag = db.query(Agent).filter(Agent.id == body.agent_id).first()
        if ag.project_id != project_id: raise HTTPException(422, "agent_id does not belong to this project.")
    r = AlertRule(project_id=project_id, user_id=user.id, name=body.name.strip(), condition_type=body.condition_type,
                  threshold_value=body.threshold_value, threshold_count=body.threshold_count, agent_id=body.agent_id,
                  severity=body.severity, enabled=body.enabled, cooldown_minutes=body.cooldown_minutes,
                  email_enabled=body.email_enabled)
    db.add(r); db.commit(); db.refresh(r)
    return rule_out(r)

@app.get("/api/v1/projects/{project_id}/alert-rules")
def list_alert_rules(project_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    require_project(db, user, project_id)
    return [rule_out(r) for r in db.query(AlertRule).filter(AlertRule.project_id == project_id).order_by(desc(AlertRule.created_at)).all()]

@app.patch("/api/v1/alert-rules/{rule_id}")
def patch_alert_rule(rule_id: str, body: AlertRulePatch, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    r = _owned_rule(db, user, rule_id)
    new_type = body.condition_type or r.condition_type
    new_thresh = body.threshold_value if body.threshold_value is not None else r.threshold_value
    new_count = body.threshold_count if body.threshold_count is not None else r.threshold_count
    _validate_rule_fields(new_type, new_thresh, new_count)
    if body.name is not None: r.name = body.name.strip()
    if body.condition_type is not None: r.condition_type = body.condition_type
    if body.threshold_value is not None: r.threshold_value = body.threshold_value
    if body.threshold_count is not None: r.threshold_count = body.threshold_count
    if body.agent_id is not None:
        if body.agent_id:
            ag = _owned_agent(db, user, body.agent_id)
            if ag.project_id != r.project_id: raise HTTPException(422, "agent_id does not belong to this rule's project.")
        r.agent_id = body.agent_id or None
    if body.severity is not None: r.severity = body.severity
    if body.enabled is not None: r.enabled = body.enabled
    if body.cooldown_minutes is not None: r.cooldown_minutes = body.cooldown_minutes
    if body.email_enabled is not None: r.email_enabled = body.email_enabled
    db.commit(); db.refresh(r)
    return rule_out(r)

@app.delete("/api/v1/alert-rules/{rule_id}")
def delete_alert_rule(rule_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    r = _owned_rule(db, user, rule_id); db.delete(r); db.commit(); return {"ok": True}

# ----- email (SMTP only; honest status tracking) -----
def _send_alert_email(db, rule: AlertRule, al: Alert, agent_name: Optional[str]) -> str:
    """Returns not_configured|skipped|sent|failed. Never fabricates delivery."""
    from .config import SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM, SMTP_TLS
    if not rule.email_enabled: return "skipped"
    if not SMTP_HOST: return "not_configured"
    prefs = db.query(NotificationPreference).filter(NotificationPreference.user_id == rule.user_id).first()
    owner = db.query(Profile).filter(Profile.id == rule.user_id).first()
    recipient = (prefs.email_address if prefs and prefs.email_enabled and prefs.email_address else None) or (owner.email if owner else None)
    if not recipient: return "failed"
    try:
        import smtplib
        from email.message import EmailMessage
        msg = EmailMessage()
        msg["Subject"] = f"[AgentOps:{al.severity}] {al.title}"
        msg["From"] = SMTP_FROM; msg["To"] = recipient
        body_lines = [al.title, "", al.description or "", f"Agent: {agent_name or '—'}",
                      f"Severity: {al.severity}", f"Time (UTC): {iso(al.created_at)}"]
        if al.execution_id: body_lines.append(f"Execution ID: {al.execution_id}")
        msg.set_content("\n".join(body_lines))
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as smtp:
            if SMTP_TLS: smtp.starttls()
            if SMTP_USER: smtp.login(SMTP_USER, SMTP_PASSWORD)
            smtp.send_message(msg)
        return "sent"
    except Exception as exc:
        log.warning("alert email failed rule=%s error=%s", rule.id, type(exc).__name__)
        return "failed"

def _create_alert(db, rule: AlertRule, agent_id, execution_id, dedupe_key, title, description):
    """Create an alert respecting dedupe + cooldown. Returns Alert or None.
    Commits on success (evaluation runs after ingestion has committed)."""
    if db.query(Alert).filter(Alert.rule_id == rule.id, Alert.dedupe_key == dedupe_key).first():
        return None
    if rule.cooldown_minutes and rule.cooldown_minutes > 0:
        latest = db.query(Alert).filter(Alert.rule_id == rule.id, Alert.agent_id.is_(agent_id) if agent_id is None else Alert.agent_id == agent_id).order_by(desc(Alert.created_at)).first()
        if latest and (_aware(datetime.now(timezone.utc)) - _aware(latest.created_at)) < timedelta(minutes=rule.cooldown_minutes):
            return None
    al = Alert(project_id=rule.project_id, rule_id=rule.id, agent_id=agent_id, execution_id=execution_id,
               title=title, description=description, severity=rule.severity, dedupe_key=dedupe_key,
               email_status="not_configured")
    db.add(al); db.flush()
    agent = db.query(Agent).filter(Agent.id == agent_id).first() if agent_id else None
    al.email_status = _send_alert_email(db, rule, al, agent.name if agent else None)
    db.commit(); db.refresh(al)
    return al

def _consecutive_failures(db, execution: Execution) -> int:
    if execution.status != "failed" or not execution.agent_id: return 0
    streak = 0
    rows = db.query(Execution).filter(Execution.agent_id == execution.agent_id, Execution.completed_at.isnot(None)).order_by(desc(Execution.started_at)).all()
    for r in rows:
        if r.id == execution.id: continue
        if r.status == "failed": streak += 1
        elif r.status == "success": break
    return streak + 1

def _evaluate_execution_alerts(db, execution: Execution):
    """Evaluate execution-based rules for a just-completed execution.
    Never raises into ingestion: failures are logged and swallowed."""
    try:
        rules = db.query(AlertRule).filter(AlertRule.project_id == execution.project_id, AlertRule.enabled.is_(True)).all()
        agent = db.query(Agent).filter(Agent.id == execution.agent_id).first() if execution.agent_id else None
        agent_name = agent.name if agent else "Unknown agent"
        total_tokens = (execution.prompt_tokens or 0) + (execution.completion_tokens or 0) if (execution.prompt_tokens is not None or execution.completion_tokens is not None) else None
        for rule in rules:
            if rule.agent_id and rule.agent_id != execution.agent_id: continue
            ct = rule.condition_type
            if ct == "execution_failure" and execution.status == "failed":
                _create_alert(db, rule, execution.agent_id, execution.id, f"exec:{execution.id}",
                              f"Execution failed: {agent_name}",
                              (execution.error or execution.input or "Execution failed")[:500])
            elif ct == "consecutive_failures" and execution.status == "failed":
                streak = _consecutive_failures(db, execution)
                if rule.threshold_count and streak >= rule.threshold_count:
                    _create_alert(db, rule, execution.agent_id, execution.id, f"exec:{execution.id}",
                                  f"{streak} consecutive failures: {agent_name}",
                                  f"The last {streak} completed executions of this agent failed.")
            elif ct == "duration_above" and execution.duration_ms is not None and rule.threshold_value and execution.duration_ms > rule.threshold_value:
                _create_alert(db, rule, execution.agent_id, execution.id, f"exec:{execution.id}",
                              f"Slow execution: {agent_name}",
                              f"Execution took {execution.duration_ms} ms (threshold {int(rule.threshold_value)} ms).")
            elif ct == "cost_above" and execution.estimated_cost is not None and rule.threshold_value and execution.estimated_cost > rule.threshold_value:
                _create_alert(db, rule, execution.agent_id, execution.id, f"exec:{execution.id}",
                              f"High estimated cost: {agent_name}",
                              f"Estimated cost ${execution.estimated_cost:.6f} exceeded threshold ${rule.threshold_value:.6f} (estimate from list pricing).")
            elif ct == "tokens_above" and total_tokens is not None and rule.threshold_value and total_tokens > rule.threshold_value:
                _create_alert(db, rule, execution.agent_id, execution.id, f"exec:{execution.id}",
                              f"High token usage: {agent_name}",
                              f"Execution used {total_tokens} tokens (threshold {int(rule.threshold_value)}).")
    except Exception:
        db.rollback()
        log.exception("alert evaluation failed for execution %s", execution.id)

def _evaluate_inactivity(db, user_id: Optional[str] = None):
    """Create inactivity alerts (daily dedupe + cooldown). Called lazily on
    alert reads, and periodically by the optional background thread."""
    try:
        q = db.query(AlertRule).filter(AlertRule.condition_type == "agent_inactivity", AlertRule.enabled.is_(True))
        if user_id: q = q.filter(AlertRule.user_id == user_id)
        now = datetime.now(timezone.utc)
        for rule in q.all():
            if not rule.threshold_value: continue
            agents_q = db.query(Agent).filter(Agent.project_id == rule.project_id)
            if rule.agent_id: agents_q = agents_q.filter(Agent.id == rule.agent_id)
            for ag in agents_q.all():
                last = _aware(ag.last_seen_at) or _aware(ag.created_at)
                if last and (now - last) > timedelta(hours=rule.threshold_value):
                    ago_h = (now - last).total_seconds() / 3600
                    _create_alert(db, rule, ag.id, None, f"inactive:{ag.id}:{now.date().isoformat()}",
                                  f"Agent inactive: {ag.name}",
                                  f"No telemetry for {ago_h:.1f} hours (threshold {rule.threshold_value:g} hours).")
    except Exception:
        db.rollback(); log.exception("inactivity evaluation failed")

@app.get("/api/v1/alerts")
def list_alerts(project_id: Optional[str] = None, severity: Optional[str] = None, unread_only: bool = False,
                limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    _evaluate_inactivity(db, user.id)
    query = db.query(Alert)
    if project_id:
        require_project(db, user, project_id); query = query.filter(Alert.project_id == project_id)
    else:
        query = query.filter(Alert.project_id.in_(user_project_ids(db, user)))
    if severity: query = query.filter(Alert.severity == severity)
    if unread_only: query = query.filter(Alert.is_read.is_(False))
    total = query.count()
    rows = query.order_by(desc(Alert.created_at)).offset(offset).limit(limit).all()
    return {"items": [alert_out(db, a) for a in rows], "total": total, "limit": limit, "offset": offset}

@app.get("/api/v1/alerts/unread-count")
def unread_alert_count(project_id: Optional[str] = None, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(Alert).filter(Alert.is_read.is_(False))
    if project_id:
        require_project(db, user, project_id); q = q.filter(Alert.project_id == project_id)
    else:
        q = q.filter(Alert.project_id.in_(user_project_ids(db, user)))
    return {"count": q.count()}

@app.patch("/api/v1/alerts/{alert_id}/read")
def mark_alert_read(alert_id: str, body: AlertReadIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    al = db.query(Alert).filter(Alert.id == alert_id).first()
    if not al or al.project_id not in user_project_ids(db, user): raise HTTPException(404, "Alert not found.")
    al.is_read = body.read; db.commit(); db.refresh(al)
    return alert_out(db, al)

@app.post("/api/v1/alerts/read-all")
def mark_all_alerts_read(project_id: Optional[str] = None, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(Alert).filter(Alert.is_read.is_(False))
    if project_id:
        require_project(db, user, project_id); q = q.filter(Alert.project_id == project_id)
    else:
        q = q.filter(Alert.project_id.in_(user_project_ids(db, user)))
    n = q.update({"is_read": True}, synchronize_session=False); db.commit()
    return {"updated": n}

@app.get("/api/v1/notification-preferences")
def get_notification_prefs(user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    p = db.query(NotificationPreference).filter(NotificationPreference.user_id == user.id).first()
    if not p: return {"email_enabled": False, "email_address": None}
    return {"email_enabled": p.email_enabled, "email_address": p.email_address}

@app.patch("/api/v1/notification-preferences")
def patch_notification_prefs(body: NotificationPrefsIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    p = db.query(NotificationPreference).filter(NotificationPreference.user_id == user.id).first()
    if not p:
        p = NotificationPreference(user_id=user.id, email_enabled=body.email_enabled, email_address=body.email_address)
        db.add(p)
    else:
        p.email_enabled = body.email_enabled; p.email_address = body.email_address
    db.commit(); db.refresh(p)
    return {"email_enabled": p.email_enabled, "email_address": p.email_address}

if ALERT_EVALUATION_INTERVAL_SECONDS and ALERT_EVALUATION_INTERVAL_SECONDS > 0:
    import threading as _threading
    def _alert_loop():
        while True:
            time.sleep(ALERT_EVALUATION_INTERVAL_SECONDS)
            _db = SessionLocal()
            try: _evaluate_inactivity(_db)
            finally: _db.close()
    _threading.Thread(target=_alert_loop, daemon=True, name="agentops-alert-evaluator").start()
    log.info("background inactivity alert evaluation every %ss", ALERT_EVALUATION_INTERVAL_SECONDS)

# ---------- analytics ----------
@app.get("/api/v1/analytics/overview")
def overview(project_id: Optional[str] = None, days: int = Query(14, ge=1, le=90),
             date_from: Optional[str] = None, date_to: Optional[str] = None,
             user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    if project_id:
        require_project(db, user, project_id); pids = [project_id]
    else:
        pids = user_project_ids(db, user)
    if not pids:
        return {"totals": {"executions": 0, "success": 0, "failed": 0, "running": 0, "success_rate": None,
                           "avg_duration_ms": None, "total_tokens": None, "estimated_cost": None, "cost_available": False},
                "series": [], "agents": [], "recent": [], "recent_errors": [], "recent_alerts": [],
                "project_count": 0, "agent_count": 0, "period": {"from": None, "to": None, "days": days}}
    start, end = _range_from_days(days, date_from, date_to)
    rows = db.query(Execution).filter(Execution.project_id.in_(pids), Execution.started_at >= start, Execution.started_at <= end).order_by(Execution.started_at).all()
    total = len(rows); success = sum(1 for r in rows if r.status == "success"); failed = sum(1 for r in rows if r.status == "failed")
    running = sum(1 for r in rows if r.status == "running")
    durations = [r.duration_ms for r in rows if r.duration_ms is not None]
    token_rows = [r for r in rows if r.prompt_tokens is not None or r.completion_tokens is not None]
    total_tokens = sum((r.prompt_tokens or 0) + (r.completion_tokens or 0) for r in token_rows) if token_rows else None
    costs = [r.estimated_cost for r in rows if r.estimated_cost is not None]
    total_cost = round(sum(costs), 6) if costs else None
    # Series: hourly buckets for ranges <= 48h ("last 24 hours"), daily otherwise.
    def _bucket_series(keyfn, keys):
        buckets = {k: {"date": k, "total": 0, "success": 0, "failed": 0, "_dur": [], "tokens": 0, "cost": 0.0, "_tok": False, "_cost": False} for k in keys}
        for r in rows:
            k = keyfn(r)
            if k not in buckets: continue
            b = buckets[k]; b["total"] += 1
            if r.status == "success": b["success"] += 1
            if r.status == "failed": b["failed"] += 1
            if r.duration_ms is not None: b["_dur"].append(r.duration_ms)
            if r.prompt_tokens is not None or r.completion_tokens is not None:
                b["tokens"] += (r.prompt_tokens or 0) + (r.completion_tokens or 0); b["_tok"] = True
            if r.estimated_cost is not None: b["cost"] += r.estimated_cost; b["_cost"] = True
        return [{"date": buckets[k]["date"], "total": buckets[k]["total"], "success": buckets[k]["success"], "failed": buckets[k]["failed"],
                 "avg_duration_ms": round(sum(buckets[k]["_dur"]) / len(buckets[k]["_dur"])) if buckets[k]["_dur"] else None,
                 "tokens": buckets[k]["tokens"] if buckets[k]["_tok"] else None,
                 "cost": round(buckets[k]["cost"], 6) if buckets[k]["_cost"] else None} for k in sorted(buckets)]
    if (end - start) <= timedelta(hours=48):
        hour_start = start.replace(minute=0, second=0, microsecond=0)
        hour_keys = []
        cur = hour_start
        while cur <= end:
            hour_keys.append(cur.isoformat()); cur += timedelta(hours=1)
        series = _bucket_series(lambda r: _aware(r.started_at).replace(minute=0, second=0, microsecond=0).isoformat(), hour_keys)
    else:
        series = _daily_series(rows, start, end)
    agents = agents_out(db, db.query(Agent).filter(Agent.project_id.in_(pids)).all())
    recent = sorted(rows, key=lambda r: r.started_at, reverse=True)[:10]
    agent_map = {a.id: a.name for a in db.query(Agent).filter(Agent.project_id.in_(pids)).all()}
    def with_name(e):
        o = exec_out(e); o["agent_name"] = agent_map.get(e.agent_id); return o
    errors = [r for r in recent if r.status == "failed"] or [r for r in sorted(rows, key=lambda r: r.started_at, reverse=True) if r.status == "failed"][:5]
    recent_alerts = db.query(Alert).filter(Alert.project_id.in_(pids)).order_by(desc(Alert.created_at)).limit(5).all()
    return {"totals": {"executions": total, "success": success, "failed": failed, "running": running,
                       "success_rate": round(success / total * 100, 1) if total else None,
                       "avg_duration_ms": round(sum(durations) / len(durations)) if durations else None,
                       "total_tokens": total_tokens, "estimated_cost": total_cost,
                       "cost_available": total_cost is not None, "tokens_available": total_tokens is not None,
                       "connected_agents": len(agents),
                       "active_agents": sum(1 for a in agents if a["status"] == "active"),
                       "idle_agents": sum(1 for a in agents if a["status"] == "idle")},
            "series": series, "agents": agents,
            "recent": [with_name(e) for e in recent], "recent_errors": [with_name(e) for e in errors[:5]],
            "recent_alerts": [alert_out(db, al) for al in recent_alerts],
            "project_count": len(pids), "agent_count": len(agents), "days": days,
            "period": {"from": iso(start), "to": iso(end), "days": days}}

# ---------- Phase 5: advanced intelligence ----------
from .intelligence import compute_health as _p5_compute_health
from .intel_analytics import (evaluate_agent as _p5_evaluate_agent, cost_intelligence as _p5_cost,
                              performance_intelligence as _p5_perf, trends as _p5_trends)
from .ai_explain import ai_configured as _p5_ai_configured, build_explanation_payload as _p5_payload, \
    explain_finding as _p5_explain, AIUnavailable as _P5AIUnavailable
from .config import INTELLIGENCE_EVALUATION_INTERVAL_SECONDS as _P5_INTERVAL, AI_PROVIDER as _P5_AI_PROVIDER, \
    AI_MODEL as _P5_AI_MODEL, HEALTH_WINDOW_DAYS as _P5_HEALTH_DAYS, HEALTH_MIN_EXECUTIONS as _P5_HEALTH_MIN

def _p5_agents(db, pids):
    if not pids: return []
    return db.query(Agent).filter(Agent.project_id.in_(pids)).all()

def _p5_lazy_evaluate(db, user, agent_id=None):
    """Evaluate accessible agents before findings reads (same lazy pattern as
    inactivity alerts). Dedupe keys + snapshot throttling keep this cheap."""
    try:
        if agent_id:
            agents = [_owned_agent(db, user, agent_id)]
        else:
            agents = _p5_agents(db, user_project_ids(db, user))
        for a in agents:
            _p5_evaluate_agent(db, a)
        db.commit()
    except Exception:
        db.rollback()

def _p5_agent_name(db, agent_id):
    if not agent_id: return None
    a = db.query(Agent).filter(Agent.id == agent_id).first()
    return a.name if a else None

def _p5_anomaly_out(db, a: AnomalyRecord):
    return {"id": a.id, "project_id": a.project_id, "agent_id": a.agent_id,
            "agent_name": _p5_agent_name(db, a.agent_id), "organization_id": a.organization_id,
            "detector": a.detector, "severity": a.severity, "title": a.title,
            "explanation": a.explanation,
            "metrics": json.loads(a.metrics_json) if a.metrics_json else {},
            "window": {"start": iso(a.window_start), "end": iso(a.window_end),
                       "baseline_start": iso(a.baseline_start), "baseline_end": iso(a.baseline_end)},
            "status": a.status, "detected_at": iso(a.detected_at), "dismissed_at": iso(a.dismissed_at)}

def _p5_insight_out(db, ins: InsightRecord):
    return {"id": ins.id, "project_id": ins.project_id, "agent_id": ins.agent_id,
            "agent_name": _p5_agent_name(db, ins.agent_id), "organization_id": ins.organization_id,
            "category": ins.category, "severity": ins.severity, "kind": ins.kind,
            "title": ins.title, "summary": ins.summary, "recommendation": ins.recommendation,
            "evidence": json.loads(ins.evidence_json) if ins.evidence_json else {},
            "status": ins.status, "generated_at": iso(ins.generated_at), "dismissed_at": iso(ins.dismissed_at)}

class _P5EvaluateIn(BaseModel):
    agent_id: Optional[str] = None

@app.post("/api/v1/intelligence/evaluate")
def p5_evaluate(body: _P5EvaluateIn, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    """Run anomaly detectors, insight generation, and health scoring now for
    the caller's agents (or a single agent). Findings are deduped; nothing
    is duplicated on re-evaluation."""
    if body.agent_id:
        agents = [_owned_agent(db, user, body.agent_id)]
    else:
        agents = _p5_agents(db, user_project_ids(db, user))
    results = [_p5_evaluate_agent(db, a) for a in agents]
    db.commit()
    return {"agents_evaluated": len(results), "results": results,
            "note": "Detectors compare the recent window against an equal-length baseline and skip agents without enough samples; skipped detectors are listed per agent."}

@app.get("/api/v1/anomalies")
def p5_list_anomalies(agent_id: Optional[str] = None, severity: Optional[str] = None, detector: Optional[str] = None,
                      status: Optional[str] = "open", project_id: Optional[str] = None,
                      limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                      user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    _p5_lazy_evaluate(db, user, agent_id if agent_id else None)
    if project_id:
        require_project(db, user, project_id); pids = [project_id]
    elif agent_id:
        pids = [_owned_agent(db, user, agent_id).project_id]
    else:
        pids = user_project_ids(db, user)
    q = db.query(AnomalyRecord).filter(AnomalyRecord.project_id.in_(pids))
    if agent_id: q = q.filter(AnomalyRecord.agent_id == agent_id)
    if severity: q = q.filter(AnomalyRecord.severity == severity)
    if detector: q = q.filter(AnomalyRecord.detector == detector)
    if status and status != "all": q = q.filter(AnomalyRecord.status == status)
    total = q.count()
    rows = q.order_by(desc(AnomalyRecord.detected_at)).offset(offset).limit(limit).all()
    return {"items": [_p5_anomaly_out(db, a) for a in rows], "total": total, "limit": limit, "offset": offset}

@app.get("/api/v1/anomalies/{anomaly_id}")
def p5_get_anomaly(anomaly_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    a = db.query(AnomalyRecord).filter(AnomalyRecord.id == anomaly_id).first()
    if not a or a.project_id not in user_project_ids(db, user): raise HTTPException(404, "Anomaly not found.")
    return _p5_anomaly_out(db, a)

@app.post("/api/v1/anomalies/{anomaly_id}/dismiss")
def p5_dismiss_anomaly(anomaly_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    a = db.query(AnomalyRecord).filter(AnomalyRecord.id == anomaly_id).first()
    if not a or a.project_id not in user_project_ids(db, user): raise HTTPException(404, "Anomaly not found.")
    a.status = "dismissed"; a.dismissed_at = datetime.now(timezone.utc); a.dismissed_by = user.id
    db.commit(); db.refresh(a)
    return _p5_anomaly_out(db, a)

@app.get("/api/v1/insights")
def p5_list_insights(agent_id: Optional[str] = None, category: Optional[str] = None, severity: Optional[str] = None,
                     status: Optional[str] = "open", project_id: Optional[str] = None,
                     limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                     user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    _p5_lazy_evaluate(db, user, agent_id if agent_id else None)
    if project_id:
        require_project(db, user, project_id); pids = [project_id]
    elif agent_id:
        pids = [_owned_agent(db, user, agent_id).project_id]
    else:
        pids = user_project_ids(db, user)
    q = db.query(InsightRecord).filter(InsightRecord.project_id.in_(pids))
    if agent_id: q = q.filter(InsightRecord.agent_id == agent_id)
    if category: q = q.filter(InsightRecord.category == category)
    if severity: q = q.filter(InsightRecord.severity == severity)
    if status and status != "all": q = q.filter(InsightRecord.status == status)
    total = q.count()
    rows = q.order_by(desc(InsightRecord.generated_at)).offset(offset).limit(limit).all()
    return {"items": [_p5_insight_out(db, i) for i in rows], "total": total, "limit": limit, "offset": offset}

@app.get("/api/v1/insights/{insight_id}")
def p5_get_insight(insight_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    ins = db.query(InsightRecord).filter(InsightRecord.id == insight_id).first()
    if not ins or ins.project_id not in user_project_ids(db, user): raise HTTPException(404, "Insight not found.")
    return _p5_insight_out(db, ins)

@app.post("/api/v1/insights/{insight_id}/dismiss")
def p5_dismiss_insight(insight_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    ins = db.query(InsightRecord).filter(InsightRecord.id == insight_id).first()
    if not ins or ins.project_id not in user_project_ids(db, user): raise HTTPException(404, "Insight not found.")
    ins.status = "dismissed"; ins.dismissed_at = datetime.now(timezone.utc); ins.dismissed_by = user.id
    db.commit(); db.refresh(ins)
    return _p5_insight_out(db, ins)

@app.post("/api/v1/insights/{insight_id}/explain")
def p5_explain_insight(insight_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    """Optional AI explanation. Only numeric evidence summaries are sent to
    the configured provider (never raw inputs/outputs); the deterministic
    finding itself is unchanged by this call."""
    ins = db.query(InsightRecord).filter(InsightRecord.id == insight_id).first()
    if not ins or ins.project_id not in user_project_ids(db, user): raise HTTPException(404, "Insight not found.")
    if not _p5_ai_configured():
        raise HTTPException(503, {"code": "ai_not_configured",
                                  "message": "AI explanations are not configured on this instance (set AI_PROVIDER=openai and AI_API_KEY). Deterministic insights remain fully available."})
    payload = _p5_payload(title=ins.title, summary=ins.summary, severity=ins.severity, kind=ins.kind,
                          category=ins.category, evidence=json.loads(ins.evidence_json or "{}"),
                          agent_name=_p5_agent_name(db, ins.agent_id))
    try:
        text = _p5_explain(payload)
    except _P5AIUnavailable as e:
        raise HTTPException(502, {"code": "ai_unavailable", "message": f"AI provider unavailable: {e} The deterministic insight is unaffected."})
    return {"insight_id": ins.id, "explanation": text, "generated_by": "ai",
            "provider": _P5_AI_PROVIDER, "model": _P5_AI_MODEL,
            "disclaimer": "AI-generated explanation of the measured evidence — verify against the numbers shown; it is not a verified fact."}

def _p5_health_live(db, agent):
    now = datetime.now(timezone.utc)
    h_start = now - timedelta(days=_P5_HEALTH_DAYS)
    h_base = h_start - timedelta(days=_P5_HEALTH_DAYS)
    cur = db.query(Execution).filter(Execution.agent_id == agent.id, Execution.started_at >= h_start, Execution.started_at < now).all()
    base = db.query(Execution).filter(Execution.agent_id == agent.id, Execution.started_at >= h_base, Execution.started_at < h_start).all()
    h = _p5_compute_health(cur, base, _P5_HEALTH_MIN)
    return h, h_start, now

@app.get("/api/v1/agents/{agent_id}/health")
def p5_agent_health(agent_id: str, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    a = _owned_agent(db, user, agent_id)
    _p5_lazy_evaluate(db, user, agent_id)
    h, h_start, now = _p5_health_live(db, a)
    snaps = (db.query(HealthSnapshot).filter(HealthSnapshot.agent_id == a.id)
             .order_by(desc(HealthSnapshot.created_at)).limit(30).all())
    return {"agent": agent_out(db, a),
            "health": {"status": h["status"], "score": h["score"], "sample_size": h["sample_size"],
                       "window": {"from": iso(h_start), "to": iso(now)},
                       "factors": h["factors"], "method": h["method"]},
            "snapshots": [{"id": s.id, "score": s.score, "status": s.status, "sample_size": s.sample_size,
                           "created_at": iso(s.created_at)} for s in reversed(snaps)],
            "note": "Score is a deterministic weighted mean of measurable factors (see method). With insufficient telemetry the status is insufficient_data and no score is shown."}

@app.get("/api/v1/analytics/health")
def p5_health_overview(project_id: Optional[str] = None, user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    if project_id:
        require_project(db, user, project_id); pids = [project_id]
    else:
        pids = user_project_ids(db, user)
    items = []
    for a in _p5_agents(db, pids):
        h, _, _ = _p5_health_live(db, a)
        items.append({"agent_id": a.id, "agent_name": a.name, "project_id": a.project_id,
                      "status": h["status"], "score": h["score"], "sample_size": h["sample_size"]})
    items.sort(key=lambda x: (x["score"] is None, x["score"] if x["score"] is not None else 0))
    scored = [i for i in items if i["score"] is not None]
    return {"agents": items, "scored_count": len(scored), "insufficient_data_count": len(items) - len(scored),
            "average_score": round(sum(i["score"] for i in scored) / len(scored), 1) if scored else None,
            "note": "Agents with insufficient telemetry are listed as insufficient_data (score null) rather than penalised with an invented score."}

def _p5_scope(db, user, project_id, agent_id):
    if agent_id:
        a = _owned_agent(db, user, agent_id)
        return [a.project_id], a
    if project_id:
        require_project(db, user, project_id)
        return [project_id], None
    return user_project_ids(db, user), None

@app.get("/api/v1/analytics/cost-intelligence")
def p5_cost_intelligence(agent_id: Optional[str] = None, project_id: Optional[str] = None,
                         days: int = Query(30, ge=1, le=90), date_from: Optional[str] = None, date_to: Optional[str] = None,
                         user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    pids, agent = _p5_scope(db, user, project_id, agent_id)
    start, end = _range_from_days(days, date_from, date_to)
    return _p5_cost(db, pids, agent_id=agent.id if agent else None, start=start, end=end)

@app.get("/api/v1/analytics/performance-intelligence")
def p5_perf_intelligence(agent_id: Optional[str] = None, project_id: Optional[str] = None,
                         days: int = Query(30, ge=1, le=90), date_from: Optional[str] = None, date_to: Optional[str] = None,
                         user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    pids, agent = _p5_scope(db, user, project_id, agent_id)
    start, end = _range_from_days(days, date_from, date_to)
    return _p5_perf(db, pids, agent_id=agent.id if agent else None, start=start, end=end)

@app.get("/api/v1/analytics/trends")
def p5_trends(range_: str = Query("7d", alias="range"), agent_id: Optional[str] = None, project_id: Optional[str] = None,
              date_from: Optional[str] = None, date_to: Optional[str] = None,
              user: Profile = Depends(get_current_user), db: Session = Depends(get_db)):
    pids, agent = _p5_scope(db, user, project_id, agent_id)
    if range_ == "24h":
        start, end = _range_from_days(1, date_from, date_to)
    elif range_ == "7d":
        start, end = _range_from_days(7, date_from, date_to)
    elif range_ == "30d":
        start, end = _range_from_days(30, date_from, date_to)
    elif range_ == "custom":
        if not date_from or not date_to:
            raise HTTPException(422, "Custom ranges require both date_from and date_to.")
        start, end = _range_from_days(7, date_from, date_to)
    else:
        raise HTTPException(422, "range must be one of 24h, 7d, 30d, custom.")
    if end <= start:
        raise HTTPException(422, "date_to must be after date_from.")
    result = _p5_trends(db, pids, agent_id=agent.id if agent else None, start=start, end=end)
    # Health score trend from stored snapshots in the window.
    sq = db.query(HealthSnapshot).filter(HealthSnapshot.project_id.in_(pids),
                                         HealthSnapshot.created_at >= start, HealthSnapshot.created_at <= end)
    if agent: sq = sq.filter(HealthSnapshot.agent_id == agent.id)
    snaps = sq.order_by(HealthSnapshot.created_at).all()
    result["health_trend"] = [{"created_at": iso(s.created_at), "score": s.score, "status": s.status,
                               "agent_id": s.agent_id} for s in snaps]
    if not snaps:
        result["health_trend_note"] = "No health snapshots in this window yet — snapshots are recorded during intelligence evaluation."
    # Anomaly history in the window.
    aq = db.query(AnomalyRecord).filter(AnomalyRecord.project_id.in_(pids),
                                        AnomalyRecord.detected_at >= start, AnomalyRecord.detected_at <= end)
    if agent: aq = aq.filter(AnomalyRecord.agent_id == agent.id)
    result["anomaly_history"] = [{"id": a.id, "detector": a.detector, "severity": a.severity, "title": a.title,
                                  "status": a.status, "detected_at": iso(a.detected_at)} for a in aq.order_by(AnomalyRecord.detected_at).all()]
    result["range"] = range_
    return result

if _P5_INTERVAL and _P5_INTERVAL > 0:
    import threading as _p5_threading
    def _p5_loop():
        while True:
            time.sleep(_P5_INTERVAL)
            _db = SessionLocal()
            try:
                for _a in _db.query(Agent).all():
                    try: _p5_evaluate_agent(_db, _a)
                    except Exception: _db.rollback()
                _db.commit()
            except Exception:
                _db.rollback()
            finally:
                _db.close()
    _p5_threading.Thread(target=_p5_loop, daemon=True, name="agentops-intelligence-evaluator").start()
    log.info("background intelligence evaluation every %ss", _P5_INTERVAL)
