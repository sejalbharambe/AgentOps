-- AgentOps initial schema (PostgreSQL / Supabase)
-- Apply with: supabase db push   (or paste into the Supabase SQL editor)
-- The FastAPI backend also creates these tables via SQLAlchemy when DATABASE_URL
-- points at Postgres; this file adds Row Level Security for direct Supabase access.

create extension if not exists pgcrypto;

create table if not exists public.profiles (
  id uuid primary key default gen_random_uuid(),
  email text unique not null,
  display_name text,
  password_hash text,               -- null for Supabase-managed users; local-auth fallback only
  created_at timestamptz not null default now()
);

create table if not exists public.projects (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  name text not null,
  description text default '',
  created_at timestamptz not null default now()
);
create index if not exists projects_user_id_idx on public.projects(user_id);

create table if not exists public.agents (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects(id) on delete cascade,
  name text not null,
  description text default '',
  framework text default 'custom',
  created_at timestamptz not null default now(),
  last_seen_at timestamptz
);
create index if not exists agents_project_id_idx on public.agents(project_id);

create table if not exists public.api_keys (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects(id) on delete cascade,
  name text default 'Default key',
  key_hash text unique not null,    -- sha256 of the plaintext key; plaintext is never stored
  key_prefix text not null,
  created_at timestamptz not null default now(),
  last_used_at timestamptz,
  revoked_at timestamptz
);
create index if not exists api_keys_project_id_idx on public.api_keys(project_id);

create table if not exists public.executions (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects(id) on delete cascade,
  agent_id uuid references public.agents(id) on delete set null,
  status text not null default 'running' check (status in ('running','success','failed')),
  input text,
  output text,
  model text,
  prompt_tokens integer,
  completion_tokens integer,
  estimated_cost double precision,  -- estimate only; null when unavailable
  error text,
  source text default 'sdk',
  metadata_json text,
  started_at timestamptz not null default now(),
  completed_at timestamptz,
  duration_ms integer
);
create index if not exists executions_project_started_idx on public.executions(project_id, started_at desc);
create index if not exists executions_agent_idx on public.executions(agent_id);

create table if not exists public.execution_events (
  id uuid primary key default gen_random_uuid(),
  execution_id uuid not null references public.executions(id) on delete cascade,
  event_type text not null,
  name text,
  input text,
  output text,
  metadata_json text,
  timestamp timestamptz not null default now(),
  duration_ms integer,
  status text
);
create index if not exists execution_events_execution_idx on public.execution_events(execution_id, timestamp);

-- Row Level Security: users can only touch their own projects' data.
alter table public.profiles enable row level security;
alter table public.projects enable row level security;
alter table public.agents enable row level security;
alter table public.api_keys enable row level security;
alter table public.executions enable row level security;
alter table public.execution_events enable row level security;

create or replace function public.owns_project(pid uuid) returns boolean language sql stable as $$
  select exists (select 1 from public.projects p where p.id = pid and p.user_id = auth.uid())
$$;

-- policies (drop-if-exists for idempotent re-runs)
drop policy if exists profiles_self on public.profiles;
create policy profiles_self on public.profiles for all using (id = auth.uid()) with check (id = auth.uid());

drop policy if exists projects_owner on public.projects;
create policy projects_owner on public.projects for all using (user_id = auth.uid()) with check (user_id = auth.uid());

drop policy if exists agents_owner on public.agents;
create policy agents_owner on public.agents for all using (public.owns_project(project_id)) with check (public.owns_project(project_id));

drop policy if exists api_keys_owner on public.api_keys;
create policy api_keys_owner on public.api_keys for all using (public.owns_project(project_id)) with check (public.owns_project(project_id));

drop policy if exists executions_owner on public.executions;
create policy executions_owner on public.executions for all using (public.owns_project(project_id)) with check (public.owns_project(project_id));

drop policy if exists execution_events_owner on public.execution_events;
create policy execution_events_owner on public.execution_events for all using (
  exists (select 1 from public.executions e where e.id = execution_id and public.owns_project(e.project_id))
) with check (
  exists (select 1 from public.executions e where e.id = execution_id and public.owns_project(e.project_id))
);
