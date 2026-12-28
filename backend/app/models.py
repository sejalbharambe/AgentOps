import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, Text, Integer, Float, Boolean, DateTime, ForeignKey, UniqueConstraint, Uuid
from sqlalchemy.orm import relationship
from .database import Base

# Matches Supabase/PostgreSQL `uuid` columns on Postgres while storing as
# strings on SQLite and always returning Python `str` values (`as_uuid=False`).
ID = Uuid(as_uuid=False, native_uuid=True)

def uid(): return str(uuid.uuid4())
def now(): return datetime.now(timezone.utc)

class Profile(Base):
    __tablename__ = "profiles"
    id = Column(ID, primary_key=True, default=uid)
    email = Column(String, unique=True, nullable=False, index=True)
    display_name = Column(String, nullable=True)
    password_hash = Column(String, nullable=True)  # null for Supabase-managed users
    created_at = Column(DateTime(timezone=True), default=now, nullable=False)

class Project(Base):
    __tablename__ = "projects"
    id = Column(ID, primary_key=True, default=uid)
    user_id = Column(ID, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    # Phase 4: owning organization (personal org auto-created per user;
    # nullable only for legacy rows during migration backfill).
    organization_id = Column(ID, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=True, default="")
    created_at = Column(DateTime(timezone=True), default=now, nullable=False)
    agents = relationship("Agent", back_populates="project", cascade="all, delete-orphan")
    api_keys = relationship("ApiKey", back_populates="project", cascade="all, delete-orphan")

class Agent(Base):
    __tablename__ = "agents"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String, nullable=False)
    description = Column(Text, nullable=True, default="")
    framework = Column(String, nullable=True, default="custom")
    integration_type = Column(String, nullable=True, default="custom")  # sdk|http|custom
    created_at = Column(DateTime(timezone=True), default=now, nullable=False)
    last_seen_at = Column(DateTime(timezone=True), nullable=True)
    project = relationship("Project", back_populates="agents")

class ApiKey(Base):
    __tablename__ = "api_keys"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String, nullable=True, default="Default key")
    key_hash = Column(String, unique=True, nullable=False, index=True)
    key_prefix = Column(String, nullable=False)
    created_at = Column(DateTime(timezone=True), default=now, nullable=False)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    project = relationship("Project", back_populates="api_keys")

class Execution(Base):
    __tablename__ = "executions"
    __table_args__ = (UniqueConstraint("project_id", "client_execution_id", name="uq_execution_client_id"),)
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(String, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    status = Column(String, nullable=False, default="running", index=True)  # running|success|failed
    input = Column(Text, nullable=True)
    output = Column(Text, nullable=True)
    model = Column(String, nullable=True)
    prompt_tokens = Column(Integer, nullable=True)
    completion_tokens = Column(Integer, nullable=True)
    estimated_cost = Column(Float, nullable=True)
    error = Column(Text, nullable=True)
    source = Column(String, nullable=True, default="sdk")
    client_execution_id = Column(String, nullable=True, index=True)
    metadata_json = Column(Text, nullable=True)
    started_at = Column(DateTime(timezone=True), default=now, nullable=False, index=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    # Phase 4: recorded payload size (input+output+error text bytes) used
    # for the ingestion-volume usage metric. 0/NULL for legacy rows.
    ingest_bytes = Column(Integer, nullable=True, default=0)
    events = relationship("ExecutionEvent", back_populates="execution", cascade="all, delete-orphan", order_by="ExecutionEvent.timestamp")
    trace = relationship("Trace", back_populates="execution", uselist=False, cascade="all, delete-orphan")

class ExecutionEvent(Base):
    __tablename__ = "execution_events"
    __table_args__ = (UniqueConstraint("execution_id", "client_event_id", name="uq_event_client_id"),)
    id = Column(String, primary_key=True, default=uid)
    execution_id = Column(String, ForeignKey("executions.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type = Column(String, nullable=False, index=True)
    name = Column(String, nullable=True)
    input = Column(Text, nullable=True)
    output = Column(Text, nullable=True)
    metadata_json = Column(Text, nullable=True)
    timestamp = Column(DateTime(timezone=True), default=now, nullable=False)
    duration_ms = Column(Integer, nullable=True)
    status = Column(String, nullable=True)
    client_event_id = Column(String, nullable=True, index=True)
    execution = relationship("Execution", back_populates="events")

# ---------------- Phase 2: tracing ----------------
class Trace(Base):
    """One trace per execution. Created explicitly by the SDK's trace mode,
    or automatically alongside legacy executions (see main._ensure_trace)."""
    __tablename__ = "traces"
    __table_args__ = (UniqueConstraint("project_id", "client_trace_id", name="uq_trace_client_id"),)
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(String, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    execution_id = Column(String, ForeignKey("executions.id", ondelete="CASCADE"), nullable=True, unique=True, index=True)
    client_trace_id = Column(String, nullable=True, index=True)
    name = Column(String, nullable=False)
    status = Column(String, nullable=False, default="running", index=True)  # running|success|failed
    started_at = Column(DateTime(timezone=True), default=now, nullable=False, index=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    metadata_json = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=now, nullable=False)
    execution = relationship("Execution", back_populates="trace")
    spans = relationship("Span", back_populates="trace", cascade="all, delete-orphan", order_by="Span.started_at")

class Span(Base):
    """One operation within a trace (LLM call, tool call, external request, custom op)."""
    __tablename__ = "spans"
    __table_args__ = (UniqueConstraint("trace_id", "client_span_id", name="uq_span_client_id"),)
    id = Column(String, primary_key=True, default=uid)
    trace_id = Column(String, ForeignKey("traces.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    parent_span_id = Column(String, ForeignKey("spans.id", ondelete="CASCADE"), nullable=True, index=True)
    parent_client_span_id = Column(String, nullable=True, index=True)  # resolves when parent span arrives (nested spans complete child-first)
    client_span_id = Column(String, nullable=True, index=True)
    span_type = Column(String, nullable=False, default="custom", index=True)  # llm|tool|http|custom|...
    name = Column(String, nullable=False)
    status = Column(String, nullable=False, default="success", index=True)  # running|success|failed
    input = Column(Text, nullable=True)
    output = Column(Text, nullable=True)
    model = Column(String, nullable=True)
    prompt_tokens = Column(Integer, nullable=True)
    completion_tokens = Column(Integer, nullable=True)
    estimated_cost = Column(Float, nullable=True)
    error_message = Column(Text, nullable=True)
    started_at = Column(DateTime(timezone=True), default=now, nullable=False, index=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    metadata_json = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=now, nullable=False)
    trace = relationship("Trace", back_populates="spans")
    parent = relationship("Span", remote_side=[id])

# ---------------- Phase 2: alerts ----------------
class AlertRule(Base):
    __tablename__ = "alert_rules"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(String, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String, nullable=False)
    condition_type = Column(String, nullable=False, index=True)
    # threshold_value semantics depend on condition_type:
    #   duration_above -> milliseconds; cost_above -> USD; tokens_above -> tokens; agent_inactivity -> hours
    threshold_value = Column(Float, nullable=True)
    threshold_count = Column(Integer, nullable=True)  # consecutive_failures: N in a row
    agent_id = Column(String, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True, index=True)  # null = all agents in project
    severity = Column(String, nullable=False, default="warning")  # info|warning|critical
    enabled = Column(Boolean, nullable=False, default=True)
    cooldown_minutes = Column(Integer, nullable=False, default=60)
    email_enabled = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=now, onupdate=now, nullable=False)

class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (UniqueConstraint("rule_id", "dedupe_key", name="uq_alert_dedupe"),)
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    rule_id = Column(String, ForeignKey("alert_rules.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(String, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    execution_id = Column(String, ForeignKey("executions.id", ondelete="SET NULL"), nullable=True, index=True)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True, default="")
    severity = Column(String, nullable=False, default="warning", index=True)
    is_read = Column(Boolean, nullable=False, default=False, index=True)
    dedupe_key = Column(String, nullable=False)
    email_status = Column(String, nullable=False, default="not_configured")  # not_configured|sent|failed|skipped
    created_at = Column(DateTime(timezone=True), default=now, nullable=False, index=True)

# ---------- Phase 4: organizations, subscriptions, usage counters ----------
class Organization(Base):
    __tablename__ = "organizations"
    id = Column(ID, primary_key=True, default=uid)
    name = Column(String, nullable=False)
    is_personal = Column(Boolean, nullable=False, default=False, index=True)
    created_at = Column(DateTime(timezone=True), default=now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=now, onupdate=now, nullable=False)

class OrganizationMember(Base):
    __tablename__ = "organization_members"
    __table_args__ = (UniqueConstraint("organization_id", "profile_id", name="uq_org_member"),)
    id = Column(ID, primary_key=True, default=uid)
    organization_id = Column(ID, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    profile_id = Column(ID, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String, nullable=False, default="member", index=True)  # owner|admin|member
    created_at = Column(DateTime(timezone=True), default=now, nullable=False)

class OrganizationInvitation(Base):
    __tablename__ = "organization_invitations"
    id = Column(ID, primary_key=True, default=uid)
    organization_id = Column(ID, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    email = Column(String, nullable=False, index=True)
    role = Column(String, nullable=False, default="member")
    token_hash = Column(String, unique=True, nullable=False, index=True)
    status = Column(String, nullable=False, default="pending", index=True)  # pending|accepted|revoked|expired
    invited_by = Column(ID, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now, nullable=False)

class Subscription(Base):
    __tablename__ = "subscriptions"
    id = Column(ID, primary_key=True, default=uid)
    organization_id = Column(ID, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    plan = Column(String, nullable=False, default="free", index=True)  # free|pro|team (config-driven entitlements)
    status = Column(String, nullable=False, default="active", index=True)  # active|trialing|past_due|canceled|incomplete
    stripe_customer_id = Column(String, nullable=True, index=True)
    stripe_subscription_id = Column(String, nullable=True, unique=True, index=True)
    current_period_start = Column(DateTime(timezone=True), nullable=True)
    current_period_end = Column(DateTime(timezone=True), nullable=True)
    cancel_at_period_end = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=now, onupdate=now, nullable=False)

class StripeEvent(Base):
    """Idempotency ledger for verified Stripe webhooks."""
    __tablename__ = "stripe_events"
    id = Column(String, primary_key=True, default=uid)
    stripe_event_id = Column(String, unique=True, nullable=False, index=True)
    event_type = Column(String, nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), default=now, nullable=False)

class ApiRequestCounter(Base):
    """Daily per-project ingestion-request counters (usage metering).
    Counted at ingestion-auth time; rolled back with the request transaction
    if the handler fails, so only accepted requests count."""
    __tablename__ = "api_request_counters"
    __table_args__ = (UniqueConstraint("project_id", "day", name="uq_api_counter_day"),)
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    day = Column(String, nullable=False, index=True)  # YYYY-MM-DD (UTC)
    count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), default=now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=now, onupdate=now, nullable=False)

# ---------------- Phase 5: intelligence ----------------
class AnomalyRecord(Base):
    """A statistical anomaly finding for one agent (recent window vs baseline).
    dedupe_key is unique among open records per agent+detector+window so
    re-evaluation never duplicates an already-open finding."""
    __tablename__ = "anomalies"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(String, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    organization_id = Column(String, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    detector = Column(String, nullable=False, index=True)  # failure_rate|duration|tokens|cost|volume_drop|tool_failures|repeated_errors|model_shift
    severity = Column(String, nullable=False, default="medium", index=True)  # low|medium|high
    title = Column(String, nullable=False)
    explanation = Column(Text, nullable=False, default="")
    metrics_json = Column(Text, nullable=True)  # observed vs baseline numbers grounding the finding
    window_start = Column(DateTime(timezone=True), nullable=False, index=True)
    window_end = Column(DateTime(timezone=True), nullable=False)
    baseline_start = Column(DateTime(timezone=True), nullable=True)
    baseline_end = Column(DateTime(timezone=True), nullable=True)
    dedupe_key = Column(String, unique=True, nullable=False, index=True)
    status = Column(String, nullable=False, default="open", index=True)  # open|dismissed|resolved
    detected_at = Column(DateTime(timezone=True), default=now, nullable=False, index=True)
    dismissed_at = Column(DateTime(timezone=True), nullable=True)
    dismissed_by = Column(String, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True)

class InsightRecord(Base):
    """Deterministic insight generated from stored telemetry. evidence_json
    carries the measured supporting numbers; kind labels facts vs estimates."""
    __tablename__ = "insights"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(String, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    organization_id = Column(String, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    category = Column(String, nullable=False, index=True)  # failures|latency|cost|tokens|tools|models|volume
    severity = Column(String, nullable=False, default="medium", index=True)
    kind = Column(String, nullable=False, default="measured")  # measured|estimate|recommendation
    title = Column(String, nullable=False)
    summary = Column(Text, nullable=False, default="")
    recommendation = Column(Text, nullable=True)
    evidence_json = Column(Text, nullable=True)
    dedupe_key = Column(String, unique=True, nullable=False, index=True)
    status = Column(String, nullable=False, default="open", index=True)  # open|dismissed
    generated_at = Column(DateTime(timezone=True), default=now, nullable=False, index=True)
    dismissed_at = Column(DateTime(timezone=True), nullable=True)
    dismissed_by = Column(String, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True)

class HealthSnapshot(Base):
    """Point-in-time agent health score with its full factor breakdown.
    score is NULL when status='insufficient_data' (never fabricated)."""
    __tablename__ = "health_snapshots"
    id = Column(String, primary_key=True, default=uid)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_id = Column(String, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id = Column(String, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    score = Column(Float, nullable=True)
    status = Column(String, nullable=False, default="insufficient_data", index=True)  # scored|insufficient_data
    breakdown_json = Column(Text, nullable=True)
    sample_size = Column(Integer, nullable=False, default=0)
    window_start = Column(DateTime(timezone=True), nullable=False)
    window_end = Column(DateTime(timezone=True), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), default=now, nullable=False, index=True)

class NotificationPreference(Base):
    __tablename__ = "notification_preferences"
    id = Column(String, primary_key=True, default=uid)
    user_id = Column(String, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    email_enabled = Column(Boolean, nullable=False, default=False)
    email_address = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), default=now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=now, onupdate=now, nullable=False)
