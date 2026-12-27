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
SUPABASE_JWKS_URL = os.getenv("SUPABASE_JWKS_URL", "") or (f"{SUPABASE_URL}/.well-known/jwks.json" if SUPABASE_URL else "")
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
    return problems


def assert_valid_config():
    problems = validate_config()
    if problems:
        raise RuntimeError("Invalid production configuration: " + " ".join(problems))
