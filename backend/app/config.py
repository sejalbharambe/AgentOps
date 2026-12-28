"""Environment configuration with production guards.

Fail-fast rules (see docs/SECURITY_AUDIT.md):
- ENVIRONMENT=production requires an explicit FRONTEND_ORIGINS list (no "*").
- Local (non-Supabase) auth is DISABLED in production unless
  ALLOW_LOCAL_AUTH=true is set explicitly. If it is enabled in production,
  AUTH_SECRET must be >= 32 chars and must not be the development default.
- SUPABASE_JWT_SECRET is the legacy HS256 path; new Supabase projects should
  use JWKS verification via SUPABASE_URL (see security.py).
"""
import os

ENVIRONMENT = os.getenv("ENVIRONMENT", "development").lower()
IS_PRODUCTION = ENVIRONMENT == "production"
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./agentops.db")
DEV_DEFAULT_SECRET = "dev-only-change-me-in-production"
AUTH_SECRET = os.getenv("AUTH_SECRET", DEV_DEFAULT_SECRET)
SUPABASE_JWT_SECRET = os.getenv("SUPABASE_JWT_SECRET", "")
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_JWKS_URL = os.getenv("SUPABASE_JWKS_URL", "") or (f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json" if SUPABASE_URL else "")
FRONTEND_ORIGINS_RAW = os.getenv("FRONTEND_ORIGINS", "http://localhost:3000")
FRONTEND_ORIGINS = [o.strip() for o in FRONTEND_ORIGINS_RAW.split(",") if o.strip()]
TOKEN_TTL_HOURS = int(os.getenv("TOKEN_TTL_HOURS", "24"))
REDIS_URL = os.getenv("REDIS_URL", "")
TRUST_PROXY_HEADERS = os.getenv("TRUST_PROXY_HEADERS", "false").lower() == "true"
RATE_LIMIT_AUTH = int(os.getenv("RATE_LIMIT_AUTH", "20"))
RATE_LIMIT_INGEST = int(os.getenv("RATE_LIMIT_INGEST", "600"))
RATE_LIMIT_API = int(os.getenv("RATE_LIMIT_API", "300"))
SENTRY_DSN = os.getenv("SENTRY_DSN", "")
# Agent activity thresholds (minutes since last telemetry) for derived status.
AGENT_ACTIVE_MINUTES = int(os.getenv("AGENT_ACTIVE_MINUTES", "5"))
AGENT_IDLE_MINUTES = int(os.getenv("AGENT_IDLE_MINUTES", "1440"))
# Optional SMTP email notifications for alerts. Unset SMTP_HOST => email_status stays "not_configured".
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "alerts@agentops.example")
SMTP_TLS = os.getenv("SMTP_TLS", "true").lower() == "true"
# Optional background inactivity-alert evaluation (seconds; 0 = disabled, evaluated lazily on reads).
ALERT_EVALUATION_INTERVAL_SECONDS = int(os.getenv("ALERT_EVALUATION_INTERVAL_SECONDS", "0"))

# ---- Phase 4: plans, usage limits, billing (Stripe) ----
# Plan entitlements are config, not code scattered around the app. Defaults
# below are starting points; override any field with PLANS_JSON, e.g.
# PLANS_JSON='{"free":{"executions":5000}}'. Prices are NEVER hardcoded in
# code or UI — they come from your Stripe price objects at checkout time.
import json as _json

_DEFAULT_PLANS = {
    "free": {"executions": 5000, "traces": 5000, "spans": 25000, "tokens": 500000,
             "ingest_bytes": 262_144_000, "api_requests": 100_000},
    "pro": {"executions": 50000, "traces": 50000, "spans": 250000, "tokens": 5_000_000,
            "ingest_bytes": 2_147_483_648, "api_requests": 1_000_000},
    "team": {"executions": 250000, "traces": 250000, "spans": 1_250_000, "tokens": 25_000_000,
             "ingest_bytes": 10_737_418_240, "api_requests": 5_000_000},
}

def _load_plans() -> dict:
    plans = {k: dict(v) for k, v in _DEFAULT_PLANS.items()}
    raw = os.getenv("PLANS_JSON", "")
    if raw:
        try:
            overrides = _json.loads(raw)
            if isinstance(overrides, dict):
                for plan, limits in overrides.items():
                    if plan in plans and isinstance(limits, dict):
                        for metric, value in limits.items():
                            if metric in plans[plan]:
                                try:
                                    plans[plan][metric] = max(0, int(value))
                                except (TypeError, ValueError):
                                    pass
        except Exception:
            pass  # invalid override JSON: fall back to defaults (logged at startup call site via plans())
    return plans

PLANS = _load_plans()
PLAN_NAMES = ("free", "pro", "team")

# What happens at a limit: "block" rejects new traces/executions with 402
# (in-flight spans/completions of already-started work are still accepted,
# and exact replays are deduplicated before any limit check, so retries
# never double-count). "warn" accepts everything and reports overage in
# usage summaries. USAGE_GRACE_PERCENT raises every limit by that percent.
USAGE_LIMIT_POLICY = os.getenv("USAGE_LIMIT_POLICY", "block").lower()
if USAGE_LIMIT_POLICY not in ("block", "warn"):
    USAGE_LIMIT_POLICY = "block"
try:
    USAGE_GRACE_PERCENT = max(0, int(os.getenv("USAGE_GRACE_PERCENT", "0")))
except ValueError:
    USAGE_GRACE_PERCENT = 0

# Stripe billing. Empty STRIPE_SECRET_KEY/STRIPE_WEBHOOK_SECRET means billing
# is UNCONFIGURED: checkout/portal endpoints return 503 and no UI control is
# presented as functional. A checkout redirect is never treated as payment —
# only verified webhooks change subscription state.
STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")
STRIPE_PRICE_PRO = os.getenv("STRIPE_PRICE_PRO", "")
STRIPE_PRICE_TEAM = os.getenv("STRIPE_PRICE_TEAM", "")
STRIPE_SUCCESS_URL = os.getenv("STRIPE_SUCCESS_URL", "")  # e.g. https://app.example.com/billing?checkout=success
STRIPE_CANCEL_URL = os.getenv("STRIPE_CANCEL_URL", "")
STRIPE_PORTAL_RETURN_URL = os.getenv("STRIPE_PORTAL_RETURN_URL", "")

def stripe_configured() -> bool:
    return bool(STRIPE_SECRET_KEY)

def stripe_price_for(plan: str) -> str:
    return {"pro": STRIPE_PRICE_PRO, "team": STRIPE_PRICE_TEAM}.get(plan, "")

# Data retention: 0 = disabled. When >0, ops can run backend/scripts/retention.py
# (or POST nothing — there is intentionally no public admin HTTP endpoint).
DATA_RETENTION_DAYS = int(os.getenv("DATA_RETENTION_DAYS", "0"))

# ---------- Phase 5: intelligence (anomalies, insights, health) ----------
# Detectors compare a recent window against an equal-length immediately
# preceding baseline window. Minimum sample sizes keep low-volume agents
# from producing statistically meaningless "anomalies".
ANOMALY_CURRENT_DAYS = int(os.getenv("ANOMALY_CURRENT_DAYS", "7"))
ANOMALY_BASELINE_DAYS = int(os.getenv("ANOMALY_BASELINE_DAYS", "7"))
ANOMALY_MIN_SAMPLES = int(os.getenv("ANOMALY_MIN_SAMPLES", "20"))
ANOMALY_MIN_METRIC_SAMPLES = int(os.getenv("ANOMALY_MIN_METRIC_SAMPLES", "10"))
ANOMALY_RELATIVE_THRESHOLD = float(os.getenv("ANOMALY_RELATIVE_THRESHOLD", "0.25"))
ANOMALY_Z_THRESHOLD = float(os.getenv("ANOMALY_Z_THRESHOLD", "2.0"))
HEALTH_MIN_EXECUTIONS = int(os.getenv("HEALTH_MIN_EXECUTIONS", "10"))
HEALTH_WINDOW_DAYS = int(os.getenv("HEALTH_WINDOW_DAYS", "30"))
INTELLIGENCE_EVALUATION_INTERVAL_SECONDS = int(os.getenv("INTELLIGENCE_EVALUATION_INTERVAL_SECONDS", "0"))

# Optional AI explanation layer (Phase 5 §8). Unset = deterministic mode only;
# nothing is sent anywhere. When provider=openai, only numeric evidence
# summaries (never raw inputs/outputs) are sent, after secret redaction.
AI_PROVIDER = os.getenv("AI_PROVIDER", "").strip().lower()  # "" | "openai"
AI_API_KEY = os.getenv("AI_API_KEY", "") or os.getenv("OPENAI_API_KEY", "")
AI_MODEL = os.getenv("AI_MODEL", "gpt-4o-mini")
AI_BASE_URL = os.getenv("AI_BASE_URL", "https://api.openai.com/v1").rstrip("/")

def ai_configured() -> bool:
    return AI_PROVIDER == "openai" and bool(AI_API_KEY)


def _env_bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    return default if v is None else v.lower() == "true"


# Local evaluation auth: on in development, OFF in production unless explicit.
ALLOW_LOCAL_AUTH = _env_bool("ALLOW_LOCAL_AUTH", not IS_PRODUCTION)


def supabase_configured() -> bool:
    return bool(SUPABASE_URL or SUPABASE_JWT_SECRET)


def validate_config() -> list[str]:
    """Return a list of fatal configuration problems (empty == OK)."""
    problems = []
    if IS_PRODUCTION:
        if not FRONTEND_ORIGINS or FRONTEND_ORIGINS == ["*"]:
            problems.append("FRONTEND_ORIGINS must list explicit origins in production (wildcard '*' is not allowed).")
        if ALLOW_LOCAL_AUTH:
            if AUTH_SECRET == DEV_DEFAULT_SECRET or len(AUTH_SECRET) < 32:
                problems.append("ALLOW_LOCAL_AUTH=true in production requires a strong AUTH_SECRET (>= 32 characters).")
        if DATABASE_URL.startswith("sqlite"):
            problems.append("Production must use PostgreSQL (Supabase) via DATABASE_URL, not SQLite.")
        if (STRIPE_PRICE_PRO or STRIPE_PRICE_TEAM) and not STRIPE_SECRET_KEY:
            problems.append("Stripe price IDs are configured but STRIPE_SECRET_KEY is empty; billing would be broken. Set both or neither.")
        if STRIPE_SECRET_KEY and not STRIPE_WEBHOOK_SECRET:
            problems.append("STRIPE_SECRET_KEY is set but STRIPE_WEBHOOK_SECRET is empty; subscription webhooks cannot be verified. Set both or neither.")
    return problems


def assert_valid_config():
    problems = validate_config()
    if problems:
        raise RuntimeError("Invalid production configuration: " + " ".join(problems))
