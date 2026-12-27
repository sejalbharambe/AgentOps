# AgentOps — Production Launch Checklist

Everything required to go from this repository to a public deployment, in order.
Items marked **[operator]** must be done with your real accounts; nothing here
was (or can be) verified from a sandbox. See `docs/DEPLOYMENT.md` for the full
guides this checklist points to.

## 1. External accounts [operator]
- [ ] Supabase project (Postgres + Auth) — or self-hosted Postgres
- [ ] Render account (backend) — blueprint: `render.yaml`
- [ ] Vercel account (frontend)
- [ ] Stripe account (only for paid plans) + Products/Prices for Pro & Team
- [ ] Optional: Redis (distributed rate limiting), SMTP (alert email), AI provider key

## 2. Database migrations (in this exact order) [operator]
Snapshot the database first (DEPLOYMENT.md §1.3), then apply:
1. `supabase/migrations/001_init.sql`
2. `supabase/migrations/002_hardening.sql`
3. `supabase/migrations/003_phase2.sql`
4. `supabase/migrations/004_phase4.sql`
5. `supabase/migrations/005_phase5.sql`
6. `supabase/migrations/006_phase6.sql` (indexes only)

All migrations are additive; rollback = redeploy previous code (no downgrade).

## 3. Environment variables [operator]
Copy `.env.example` values into Render/Vercel. Minimum production set on the backend:
- `ENVIRONMENT=production`, `DATABASE_URL`, `SUPABASE_URL` (+ `SUPABASE_JWT_SECRET` for legacy HS256 projects only), `AUTH_SECRET` (strong, random), `FRONTEND_ORIGINS` (explicit https origins — wildcard is rejected in production), `ALLOW_LOCAL_AUTH=false`
- Frontend (Vercel): `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, `API_INTERNAL_URL` (backend internal URL used by the Next.js proxy)
- Optional but recommended: `REDIS_URL`, `SMTP_*`, `SENTRY_DSN`
- Plans/billing: `PLANS_JSON` (overrides), `USAGE_LIMIT_POLICY`, `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_PRO`, `STRIPE_PRICE_TEAM`
- Intelligence: `ANOMALY_*`, `HEALTH_*`, `INTELLIGENCE_EVALUATION_INTERVAL_SECONDS`, optional `AI_PROVIDER`/`AI_API_KEY`/`AI_MODEL`
Verify with `GET /health` (status ok, version, supabase_configured, rate_limiter) and a forced bad-config boot (production refuses to start with insecure settings).

## 4. Payments (Stripe) [operator]
Follow DEPLOYMENT.md "Phase 4 notes → Stripe setup": create Prices, set env vars, register webhook `https://<backend>/api/v1/billing/webhook` for `customer.subscription.*`, `checkout.session.completed`, `invoice.payment_failed`, test end-to-end (checkout → plan changes only via webhook; test duplicate delivery). Until this is done, billing honestly reports "not configured" and limits still enforce.

## 5. Scheduled jobs [operator]
- [ ] Retention: cron/Render Cron Job running `cd backend && python -m scripts.retention --days <N>` (set `DATA_RETENTION_DAYS` to match)
- [ ] Optional: `INTELLIGENCE_EVALUATION_INTERVAL_SECONDS` for background anomaly/insight/health evaluation

## 6. Legal & launch content [operator]
- [ ] Fill every `[PLACEHOLDER]` in `/privacy` and `/terms` (legal entity, contact email, effective date, subprocessors, governing law) and have them legally reviewed — drafts are **not** legal advice
- [ ] Replace the support contact placeholder wherever shown in-app/docs
- [ ] Confirm pricing presentation matches your Stripe Prices (the landing page deliberately shows no invented dollar figures)

## 7. Smoke tests before announcing
- [ ] Signup → personal organization → dashboard onboarding checklist progresses
- [ ] Create project + API key → connect with Python SDK, JS SDK, and one HTTP/OTEL sample → executions/traces appear
- [ ] Invite a teammate → role-gated access behaves (member cannot change billing/delete org)
- [ ] Trigger a failure alert rule; check notification center + unread badge (desktop & mobile)
- [ ] Billing page shows Free plan + real usage; (with Stripe) upgrade sandbox checkout → webhook flips plan; portal opens
- [ ] Insights/Anomalies/Cost Intelligence load; AI button reports unconfigured honestly if no AI key set

## 8. Known limitations to disclose
See README "Honest MVP limits" and DEPLOYMENT.md Phase 4/5 notes (OTLP subset, estimate-only costs, invitation email not wired, calendar-month billing period until Stripe webhooks set dates).

## Status from Phase 6 verification (this repo)
- Code complete & locally regression-tested: backend suite, JS SDK tests, frontend production build, live local E2E (SDKs/HTTP/OTEL/dashboard flows).
- **Not** deployed to real Render/Vercel/Supabase/Stripe from here — items above require your accounts. Do not announce until §7 passes on the real deployment.
