-- Phase 6: composite indexes for agent-window and span-window analytics.
-- Additive only (indexes don't change data). Run after 001-005.
-- Rollback: indexes may be dropped harmlessly; no data migration involved.

create index if not exists executions_agent_started_idx
  on public.executions(agent_id, started_at desc);
create index if not exists spans_project_started_idx
  on public.spans(project_id, started_at desc);
create index if not exists traces_agent_started_idx
  on public.traces(agent_id, started_at desc);
