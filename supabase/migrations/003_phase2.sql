-- Phase 2: traces, spans, alert rules, alerts, notification preferences.
-- Additive only. Safe to run over a Phase 1 database.

alter table public.agents
  add column if not exists integration_type text default 'custom';

create table if not exists public.traces (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects(id) on delete cascade,
  agent_id uuid references public.agents(id) on delete set null,
  execution_id uuid unique references public.executions(id) on delete cascade,
  client_trace_id text,
  name text not null,
  status text not null default 'running' check (status in ('running','success','failed')),
  started_at timestamptz not null default now(),
  completed_at timestamptz,
  duration_ms integer,
  metadata_json text,
  created_at timestamptz not null default now()
);
create index if not exists traces_project_started_idx on public.traces(project_id, started_at desc);
create index if not exists traces_agent_idx on public.traces(agent_id);
create unique index if not exists uq_trace_client_id
  on public.traces (project_id, client_trace_id) where client_trace_id is not null;

create table if not exists public.spans (
  id uuid primary key default gen_random_uuid(),
  trace_id uuid not null references public.traces(id) on delete cascade,
  project_id uuid not null references public.projects(id) on delete cascade,
  parent_span_id uuid references public.spans(id) on delete cascade,
  parent_client_span_id text,
  client_span_id text,
  span_type text not null default 'custom',
  name text not null,
  status text not null default 'success' check (status in ('running','success','failed')),
  input text,
  output text,
  model text,
  prompt_tokens integer,
  completion_tokens integer,
  estimated_cost double precision,
  error_message text,
  started_at timestamptz not null default now(),
  completed_at timestamptz,
  duration_ms integer,
  metadata_json text,
  created_at timestamptz not null default now()
);
create index if not exists spans_trace_started_idx on public.spans(trace_id, started_at);
create index if not exists spans_project_type_idx on public.spans(project_id, span_type);
create index if not exists spans_parent_idx on public.spans(parent_span_id);
create unique index if not exists uq_span_client_id
  on public.spans (trace_id, client_span_id) where client_span_id is not null;

create table if not exists public.alert_rules (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects(id) on delete cascade,
  user_id uuid not null references public.profiles(id) on delete cascade,
  name text not null,
  condition_type text not null check (condition_type in (
    'execution_failure','consecutive_failures','duration_above',
    'cost_above','tokens_above','agent_inactivity')),
  threshold_value double precision,
  threshold_count integer,
  agent_id uuid references public.agents(id) on delete cascade,
  severity text not null default 'warning' check (severity in ('info','warning','critical')),
  enabled boolean not null default true,
  cooldown_minutes integer not null default 60,
  email_enabled boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists alert_rules_project_idx on public.alert_rules(project_id);

create table if not exists public.alerts (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects(id) on delete cascade,
  rule_id uuid not null references public.alert_rules(id) on delete cascade,
  agent_id uuid references public.agents(id) on delete set null,
  execution_id uuid references public.executions(id) on delete set null,
  title text not null,
  description text default '',
  severity text not null default 'warning',
  is_read boolean not null default false,
  dedupe_key text not null,
  email_status text not null default 'not_configured',
  created_at timestamptz not null default now(),
  constraint uq_alert_dedupe unique (rule_id, dedupe_key)
);
create index if not exists alerts_project_created_idx on public.alerts(project_id, created_at desc);
create index if not exists alerts_unread_idx on public.alerts(project_id, is_read);

create table if not exists public.notification_preferences (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null unique references public.profiles(id) on delete cascade,
  email_enabled boolean not null default false,
  email_address text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Backfill one trace per existing execution (additive, idempotent).
insert into public.traces (project_id, agent_id, execution_id, name, status, started_at, completed_at, duration_ms)
select e.project_id, e.agent_id, e.id, coalesce(a.name, 'Execution'), e.status, e.started_at, e.completed_at, e.duration_ms
from public.executions e
left join public.agents a on a.id = e.agent_id
left join public.traces t on t.execution_id = e.id
where t.id is null;

-- RLS: same ownership model as Phase 1.
alter table public.traces enable row level security;
alter table public.spans enable row level security;
alter table public.alert_rules enable row level security;
alter table public.alerts enable row level security;
alter table public.notification_preferences enable row level security;

drop policy if exists traces_owner on public.traces;
create policy traces_owner on public.traces for all
  using (public.owns_project(project_id)) with check (public.owns_project(project_id));

drop policy if exists spans_owner on public.spans;
create policy spans_owner on public.spans for all
  using (public.owns_project(project_id)) with check (public.owns_project(project_id));

drop policy if exists alert_rules_owner on public.alert_rules;
create policy alert_rules_owner on public.alert_rules for all
  using (public.owns_project(project_id) and user_id = auth.uid())
  with check (public.owns_project(project_id) and user_id = auth.uid());

drop policy if exists alerts_owner on public.alerts;
create policy alerts_owner on public.alerts for all
  using (public.owns_project(project_id)) with check (public.owns_project(project_id));

drop policy if exists notif_prefs_self on public.notification_preferences;
create policy notif_prefs_self on public.notification_preferences for all
  using (user_id = auth.uid()) with check (user_id = auth.uid());
