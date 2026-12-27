# Phase 6 Product Audit (pre-implementation findings)

Audit method: code inspection of every page/route, navigation, and the main
backend query paths, plus confirmation-dialog and empty-state coverage checks.
Status column is updated as fixes land in Phase 6.

## Findings

| # | Area | Finding | Severity | Status |
|---|------|---------|----------|--------|
| 1 | Onboarding | Dashboard empty state is generic text; a brand-new user has no project/agent and no guided first steps (create project → connect agent → send test event), even though Connect Agent supports all three. Steps were not reflected from real account state. | High (first-run) | Fixed: real-data checklist on Overview |
| 2 | Navigation | Sidebar is a flat list of 13 items mixing monitoring, intelligence, and workspace config; mobile nav lacks the unread-alerts badge shown on desktop. | Medium | Fixed: grouped sidebar + mobile badge |
| 3 | Landing | Feature grid predates Phase 5 (no anomaly detection, insights, health score, or cost intelligence). No FAQ. Footer has no Privacy/Terms links (pages did not exist). Pricing copy is honest but terse. | Medium | Fixed: updated features, FAQ, legal pages + footer links |
| 4 | Legal | No Privacy Policy or Terms of Service pages (required for public SaaS launch). | High (launch) | Fixed: draft pages with explicit business-identity placeholders |
| 5 | Performance (backend) | `agent_out()` runs 3 queries per agent (count, latest, full stats scan); agent lists and overview multiply this (N+1) even though aggregates can be computed in grouped SQL. | Medium | Fixed: batched `agents_out()` grouped aggregates |
| 6 | Performance (DB) | Agent-window queries filter `(agent_id, started_at)` and span windows `(project_id, started_at)`; only single-column indexes exist for those. | Low | Fixed: additive migration 006 composite indexes |
| 7 | Security review | No regressions found in audit: org role gates, billing member restrictions, webhook signature+idempotency, API-key hashing/one-time display, prod CORS wildcard rejection, and cross-user 404 isolation all present. Phase-6 regression tests added to lock this in (incl. new Phase-5 endpoints). | — | Verified + tests added |
| 8 | Responsive/a11y | Mobile nav exists (scrollable chips); icon-only buttons carry `aria-label`s; forms use labels. No broken navigation found; active states consistent. Landing preview is labelled illustrative (honest). | Low | Verified; mobile unread badge added (#2) |
| 9 | Destructive actions | Agent/project/invite/member/alert-rule/API-key destructive actions all confirm first. No change needed. | — | Verified |
| 10 | Empty states | All major pages have empty states; dashboard's was the weakest (see #1). Insights/Anomalies empty copy explains sample thresholds — kept. | Low | Mostly verified; #1 fixed |
| 11 | Docs | README/INTEGRATIONS/DEPLOYMENT accurate through Phase 5; no single production launch checklist existed. | Medium | Fixed: `docs/LAUNCH_CHECKLIST.md` |
| 12 | Billing | Stripe remains unconfigured in this environment by design; flows verified by tests with fake transport + signed webhooks (Phase 4). No change; live verification pending real credentials. | — | Verified (tests); live pending |

## Launch blockers identified
- #4 legal pages missing → resolved with drafts (placeholders must be filled before public launch; no legal review claimed).
- #1 first-run journey weak → resolved.
- External: real Stripe/Supabase/Render/Vercel configuration (cannot be completed from this sandbox; see LAUNCH_CHECKLIST.md).
