-- Phase 1.5 hardening: idempotency keys + supporting indexes.
-- Idempotent: safe to run more than once.

alter table public.executions
  add column if not exists client_execution_id text;

alter table public.execution_events
  add column if not exists client_event_id text;

-- Partial unique indexes: allow many NULLs, forbid duplicate client ids
-- within the same project / execution (SDK retry safety).
create unique index if not exists uq_execution_client_id
  on public.executions (project_id, client_execution_id)
  where client_execution_id is not null;

create unique index if not exists uq_event_client_id
  on public.execution_events (execution_id, client_event_id)
  where client_event_id is not null;

create index if not exists executions_status_started_idx
  on public.executions (status, started_at desc);

create index if not exists api_keys_active_idx
  on public.api_keys (key_hash) where revoked_at is null;

create index if not exists execution_events_type_idx
  on public.execution_events (event_type);
