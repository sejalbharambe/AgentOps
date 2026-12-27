-- Phase 4: organizations, subscriptions, usage metering.
-- Additive only. Safe to run over a Phase 3 database. Existing users get a
-- personal organization (as owner), their projects move into it, and every
-- organization gets a Free subscription.

create table if not exists public.organizations (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  is_personal boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists organizations_personal_idx on public.organizations(is_personal);

alter table public.projects
  add column if not exists organization_id uuid references public.organizations(id) on delete cascade;

create table if not exists public.organization_members (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references public.organizations(id) on delete cascade,
  profile_id uuid not null references public.profiles(id) on delete cascade,
  role text not null default 'member' check (role in ('owner','admin','member')),
  created_at timestamptz not null default now(),
  unique (organization_id, profile_id)
);
create index if not exists org_members_profile_idx on public.organization_members(profile_id);

create table if not exists public.organization_invitations (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references public.organizations(id) on delete cascade,
  email text not null,
  role text not null default 'member' check (role in ('admin','member')),
  token_hash text not null unique,
  status text not null default 'pending' check (status in ('pending','accepted','revoked','expired')),
  invited_by uuid references public.profiles(id) on delete set null,
  expires_at timestamptz,
  accepted_at timestamptz,
  created_at timestamptz not null default now()
);
create index if not exists org_invitations_org_idx on public.organization_invitations(organization_id);
create index if not exists org_invitations_email_idx on public.organization_invitations(email);

create table if not exists public.subscriptions (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null unique references public.organizations(id) on delete cascade,
  plan text not null default 'free' check (plan in ('free','pro','team')),
  status text not null default 'active' check (status in ('active','trialing','past_due','canceled','incomplete')),
  stripe_customer_id text,
  stripe_subscription_id text unique,
  current_period_start timestamptz,
  current_period_end timestamptz,
  cancel_at_period_end boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists subscriptions_customer_idx on public.subscriptions(stripe_customer_id);
create index if not exists subscriptions_plan_idx on public.subscriptions(plan);

create table if not exists public.stripe_events (
  id uuid primary key default gen_random_uuid(),
  stripe_event_id text not null unique,
  event_type text not null,
  created_at timestamptz not null default now()
);

create table if not exists public.api_request_counters (
  id uuid primary key default gen_random_uuid(),
  project_id uuid not null references public.projects(id) on delete cascade,
  day text not null,
  count integer not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (project_id, day)
);

alter table public.executions
  add column if not exists ingest_bytes integer default 0;

create index if not exists executions_project_started_idx on public.executions(project_id, started_at desc);
create index if not exists projects_org_idx on public.projects(organization_id);

-- Backfill: personal organization per existing user, owner membership,
-- projects reassigned, Free subscription per organization. Idempotent.
insert into public.organizations (id, name, is_personal)
select gen_random_uuid(), coalesce(p.display_name, p.email) || '''s organization', true
from public.profiles p
where not exists (
  select 1 from public.organization_members m
  join public.organizations o on o.id = m.organization_id
  where m.profile_id = p.id and o.is_personal and m.role = 'owner'
);

insert into public.organization_members (organization_id, profile_id, role)
select o.id, p.id, 'owner'
from public.profiles p
join public.organizations o on o.is_personal
  and o.id not in (select organization_id from public.organization_members where profile_id = p.id)
where not exists (
  select 1 from public.organization_members m where m.organization_id = o.id and m.profile_id = p.id
);

update public.projects pr
set organization_id = m.organization_id
from public.organization_members m
join public.organizations o on o.id = m.organization_id and o.is_personal
where pr.user_id = m.profile_id and pr.organization_id is null;

insert into public.subscriptions (organization_id, plan, status)
select o.id, 'free', 'active' from public.organizations o
where not exists (select 1 from public.subscriptions s where s.organization_id = o.id);

-- RLS: organization membership helper + widened project ownership.
create or replace function public.is_org_member(oid uuid) returns boolean language sql stable as $$
  select exists (select 1 from public.organization_members m where m.organization_id = oid and m.profile_id = auth.uid())
$$;

create or replace function public.owns_project(pid uuid) returns boolean language sql stable as $$
  select exists (
    select 1 from public.projects p
    where p.id = pid and (
      p.user_id = auth.uid()
      or (p.organization_id is not null and public.is_org_member(p.organization_id))
    )
  )
$$;

alter table public.organizations enable row level security;
alter table public.organization_members enable row level security;
alter table public.organization_invitations enable row level security;
alter table public.subscriptions enable row level security;
alter table public.stripe_events enable row level security;
alter table public.api_request_counters enable row level security;

drop policy if exists organizations_member on public.organizations;
create policy organizations_member on public.organizations for all
  using (public.is_org_member(id)) with check (public.is_org_member(id));

drop policy if exists org_members_self on public.organization_members;
create policy org_members_self on public.organization_members for all
  using (profile_id = auth.uid() or public.is_org_member(organization_id))
  with check (public.is_org_member(organization_id));

drop policy if exists org_invitations_member on public.organization_invitations;
create policy org_invitations_member on public.organization_invitations for all
  using (public.is_org_member(organization_id)) with check (public.is_org_member(organization_id));

drop policy if exists subscriptions_member on public.subscriptions;
create policy subscriptions_member on public.subscriptions for all
  using (public.is_org_member(organization_id)) with check (public.is_org_member(organization_id));

-- stripe_events: backend-only (service role bypasses RLS); deny direct access.
drop policy if exists stripe_events_none on public.stripe_events;
create policy stripe_events_none on public.stripe_events for all using (false) with check (false);

drop policy if exists api_counters_owner on public.api_request_counters;
create policy api_counters_owner on public.api_request_counters for all
  using (public.owns_project(project_id)) with check (public.owns_project(project_id));

drop policy if exists projects_owner on public.projects;
create policy projects_owner on public.projects for all
  using (user_id = auth.uid() or (organization_id is not null and public.is_org_member(organization_id)))
  with check (user_id = auth.uid() or (organization_id is not null and public.is_org_member(organization_id)));
