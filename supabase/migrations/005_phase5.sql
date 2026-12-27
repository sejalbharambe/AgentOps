-- Phase 5: Advanced intelligence (anomalies, insights, health snapshots)
-- Additive only: three new tables. No existing tables/columns changed.
-- Run after 001-004. Snapshot before migrating (see docs/DEPLOYMENT.md §1.3).
-- Rollback: redeploy previous code; these tables are simply unused.

create table if not exists public.anomalies (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects(id) on delete cascade,
  agent_id uuid references public.agents(id) on delete set null,
  organization_id uuid references public.organizations(id) on delete set null,
  detector varchar not null,
  severity varchar not null default 'medium',
  title varchar not null,
  explanation text not null default '',
  metrics_json text,
  window_start timestamptz not null,
  window_end timestamptz not null,
  baseline_start timestamptz,
  baseline_end timestamptz,
  dedupe_key varchar not null,
  status varchar not null default 'open',
  detected_at timestamptz not null default now(),
  dismissed_at timestamptz,
  dismissed_by uuid references public.profiles(id) on delete set null
);
create unique index if not exists anomalies_dedupe_idx on public.anomalies(dedupe_key);
create index if not exists anomalies_project_detected_idx on public.anomalies(project_id, detected_at desc);
create index if not exists anomalies_agent_idx on public.anomalies(agent_id);
create index if not exists anomalies_status_idx on public.anomalies(status);

create table if not exists public.insights (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects(id) on delete cascade,
  agent_id uuid references public.agents(id) on delete set null,
  organization_id uuid references public.organizations(id) on delete set null,
  category varchar not null,
  severity varchar not null default 'medium',
  kind varchar not null default 'measured',
  title varchar not null,
  summary text not null default '',
  recommendation text,
  evidence_json text,
  dedupe_key varchar not null,
  status varchar not null default 'open',
  generated_at timestamptz not null default now(),
  dismissed_at timestamptz,
  dismissed_by uuid references public.profiles(id) on delete set null
);
create unique index if not exists insights_dedupe_idx on public.insights(dedupe_key);
create index if not exists insights_project_generated_idx on public.insights(project_id, generated_at desc);
create index if not exists insights_agent_idx on public.insights(agent_id);
create index if not exists insights_status_idx on public.insights(status);

create table if not exists public.health_snapshots (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects(id) on delete cascade,
  agent_id uuid not null references public.agents(id) on delete cascade,
  organization_id uuid references public.organizations(id) on delete set null,
  score double precision,
  status varchar not null default 'insufficient_data',
  breakdown_json text,
  sample_size int not null default 0,
  window_start timestamptz not null,
  window_end timestamptz not null,
  created_at timestamptz not null default now()
);
create index if not exists health_snapshots_agent_created_idx on public.health_snapshots(agent_id, created_at desc);
create index if not exists health_snapshots_project_idx on public.health_snapshots(project_id);

-- Row-level security: same project-ownership model as phases 1-4
-- (owns_project() already includes organization membership from 004).
alter table public.anomalies enable row level security;
alter table public.insights enable row level security;
alter table public.health_snapshots enable row level security;

drop policy if exists anomalies_select on public.anomalies;
create policy anomalies_select on public.anomalies for select
  using (public.owns_project(project_id));
drop policy if exists insights_select on public.insights;
create policy insights_select on public.insights for select
  using (public.owns_project(project_id));
drop policy if exists health_snapshots_select on public.health_snapshots;
create policy health_snapshots_select on public.health_snapshots for select
  using (public.owns_project(project_id));
-- Writes happen only through the backend service role (no insert/update
-- policies for anon/authenticated, matching executions/traces behavior).
