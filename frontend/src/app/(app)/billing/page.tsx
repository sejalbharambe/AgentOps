"use client";
import * as React from "react";
import { CreditCard, ExternalLink } from "lucide-react";
import { api, fmtDate, fmtNum, type Organization, type PlansInfo, type SubscriptionInfo } from "@/lib/api";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge, Select, Skeleton } from "@/components/ui/field";
import { PageHeader } from "@/components/shared";

const METRIC_LABELS: Record<string, string> = {
  executions: "Executions", traces: "Traces", spans: "Spans",
  tokens: "Tokens", ingest_bytes: "Ingestion volume", api_requests: "API requests",
};
function fmtMetric(key: string, v: number | null | undefined): string {
  if (v == null) return "—";
  if (key === "ingest_bytes") {
    if (v >= 1_073_741_824) return `${(v / 1_073_741_824).toFixed(2)} GB`;
    if (v >= 1_048_576) return `${(v / 1_048_576).toFixed(1)} MB`;
    return `${v.toLocaleString()} B`;
  }
  return v.toLocaleString();
}
function planTone(p: string): "green" | "blue" | "amber" | "zinc" | "red" {
  return p === "pro" ? "blue" : p === "team" ? "amber" : p === "active" ? "green" : p === "past_due" ? "red" : "zinc";
}

export default function BillingPage() {
  const [orgs, setOrgs] = React.useState<Organization[]>([]);
  const [orgId, setOrgId] = React.useState("");
  const [data, setData] = React.useState<SubscriptionInfo | null>(null);
  const [plans, setPlans] = React.useState<PlansInfo | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [msg, setMsg] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState("");

  React.useEffect(() => {
    api<Organization[]>("/api/v1/organizations").then((os) => {
      setOrgs(os);
      const personal = os.find((o) => o.is_personal) || os[0];
      if (personal) setOrgId(personal.id);
    }).catch((e) => setError(e.message));
    api<PlansInfo>("/api/v1/billing/plans").then(setPlans).catch(() => {});
  }, []);

  const load = React.useCallback(() => {
    if (!orgId) return;
    api<SubscriptionInfo>(`/api/v1/billing/subscription?organization_id=${orgId}`).then(setData).catch((e) => setError(e.message));
  }, [orgId]);
  React.useEffect(load, [load]);
  React.useEffect(() => {
    if (new URLSearchParams(window.location.search).get("checkout") === "success") {
      setMsg("Checkout completed — your plan updates automatically once the payment provider confirms via webhook (usually seconds). Refreshing won't change it until then.");
    }
  }, []);

  const checkout = async (plan: string) => {
    setBusy(plan); setError(null); setMsg(null);
    try {
      const r = await api<{ checkout_url: string }>("/api/v1/billing/checkout", { method: "POST", body: JSON.stringify({ plan, organization_id: orgId }) });
      if (r.checkout_url) window.location.href = r.checkout_url;
    } catch (e) { setError(e instanceof Error ? e.message : "Checkout failed."); } finally { setBusy(""); }
  };
  const portal = async () => {
    setBusy("portal"); setError(null);
    try {
      const r = await api<{ portal_url: string }>("/api/v1/billing/portal", { method: "POST", body: JSON.stringify({ organization_id: orgId }) });
      if (r.portal_url) window.location.href = r.portal_url;
    } catch (e) { setError(e instanceof Error ? e.message : "Could not open billing portal."); } finally { setBusy(""); }
  };

  const isMember = data?.organization.role === "member";

  return (
    <>
      <PageHeader title="Billing & Usage" description="Your plan, real usage from stored telemetry, and period limits. Upgrades take effect when the payment provider confirms — never on redirect alone."
        action={<div className="w-56"><Select value={orgId} onChange={(e) => setOrgId(e.target.value)} aria-label="Organization">
          {orgs.map((o) => <option key={o.id} value={o.id}>{o.name}{o.is_personal ? " (personal)" : ""}</option>)}
        </Select></div>} />
      {error && <p className="mb-4 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</p>}
      {msg && <p className="mb-4 rounded-xl bg-blue-50 px-4 py-3 text-sm text-blue-800 dark:bg-blue-950 dark:text-blue-200">{msg}</p>}
      {!data ? <Skeleton className="h-80" /> : (
        <>
          <div className="grid gap-4 lg:grid-cols-3">
            <Card><CardHeader title="Current plan" /><CardContent className="space-y-3">
              <div className="flex items-center gap-2">
                <span className="text-2xl font-semibold capitalize">{data.subscription.plan}</span>
                <Badge tone={planTone(data.subscription.status)}>{data.subscription.status}</Badge>
                {data.subscription.cancel_at_period_end && <Badge tone="amber">cancels at period end</Badge>}
              </div>
              <p className="text-sm text-zinc-500">
                {data.organization.name} · your role: <span className="font-medium text-zinc-700 dark:text-zinc-200">{data.organization.role}</span>
              </p>
              <p className="text-sm text-zinc-500">
                Billing period: {fmtDate(data.subscription.current_period_start)} → {fmtDate(data.subscription.current_period_end)}
                {!data.subscription.current_period_start && <> (calendar month; set by the payment provider on paid plans)</>}
              </p>
              <p className="text-xs text-zinc-500">
                Usage period: {fmtDate(data.usage.period_start)} → {fmtDate(data.usage.period_end)}
                {plans ? ` · policy at limit: ${plans.usage_policy === "block" ? "new traces pause (402) until reset or upgrade; started traces still complete" : "accept & report overage"}${plans.grace_percent ? ` · +${plans.grace_percent}% grace` : ""}` : ""}
              </p>
              {!data.billing_configured && (
                <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-950/60 dark:text-amber-200">
                  Online billing is not configured on this instance (switch on Stripe in deployment env to enable checkout).
                  Your plan and limits below are fully enforced either way.
                </p>
              )}
              {data.manage_available && !isMember && (
                <Button onClick={portal} disabled={busy === "portal"}><ExternalLink className="h-4 w-4" /> {busy === "portal" ? "Opening…" : "Manage subscription"}</Button>
              )}
              {isMember && <p className="text-xs text-zinc-500">Members can view usage; owners/admins manage the plan.</p>}
            </CardContent></Card>

            <Card className="lg:col-span-2"><CardHeader title="Usage this period" description="Calculated from stored telemetry — no estimated or carried-over numbers." /><CardContent className="space-y-4">
              {Object.entries(METRIC_LABELS).map(([key, label]) => {
                const m = data.usage.metrics[key];
                if (!m) return null;
                const pct = m.limit ? Math.min(100, (m.used / m.limit) * 100) : 0;
                return (
                  <div key={key}>
                    <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2 text-sm">
                      <span className="font-medium">{label}
                        {m.at_or_over_limit && <Badge tone="red">limit reached</Badge>}
                        {!m.at_or_over_limit && m.near_limit && <Badge tone="amber">near limit</Badge>}
                      </span>
                      <span className="text-zinc-600 dark:text-zinc-300">
                        {fmtMetric(key, m.used)} <span className="text-zinc-400">/ {fmtMetric(key, m.limit)}</span>
                        {m.remaining != null && <span className="text-zinc-400"> · {fmtMetric(key, m.remaining)} left</span>}
                      </span>
                    </div>
                    <div className="h-2 overflow-hidden rounded-full bg-zinc-100 dark:bg-zinc-800">
                      <div className={`h-full rounded-full ${m.at_or_over_limit ? "bg-red-500" : m.near_limit ? "bg-amber-500" : "bg-emerald-500"}`} style={{ width: `${pct}%` }} />
                    </div>
                    {key === "tokens" && !data.usage.tokens_reported && <p className="mt-1 text-xs text-zinc-400">No token usage reported by your agents yet — this counts reported usage only.</p>}
                    {key === "ingest_bytes" && <p className="mt-1 text-xs text-zinc-400">Bytes of accepted trace/execution creation payloads.</p>}
                  </div>
                );
              })}
            </CardContent></Card>
          </div>

          <Card className="mt-4"><CardHeader title="Plans" description="Limits per billing period. Prices are set in Stripe at checkout — AgentOps never invents a price." /><CardContent>
            <div className="grid gap-4 md:grid-cols-3">
              {(["free", "pro", "team"] as const).map((plan) => {
                const info = plans?.plans[plan];
                const current = data.subscription.plan === plan;
                return (
                  <div key={plan} className={`rounded-xl border px-4 py-4 ${current ? "border-zinc-900 dark:border-white" : "border-zinc-200 dark:border-zinc-800"}`}>
                    <div className="flex items-center justify-between">
                      <h3 className="font-semibold capitalize">{plan}</h3>
                      {current && <Badge tone="zinc">current</Badge>}
                    </div>
                    <ul className="mt-3 space-y-1 text-xs text-zinc-500">
                      {info && Object.entries(METRIC_LABELS).map(([k, label]) => (
                        <li key={k} className="flex justify-between"><span>{label}</span><span className="font-medium text-zinc-700 dark:text-zinc-200">{fmtMetric(k, info.limits[k])}</span></li>
                      ))}
                    </ul>
                    {plan !== "free" && (
                      current
                        ? <p className="mt-3 text-xs text-zinc-500">Use “Manage subscription” above to upgrade, downgrade, or cancel in the billing portal.</p>
                        : data.checkout_available[plan] && !isMember
                          ? <Button className="mt-4 w-full" onClick={() => checkout(plan)} disabled={busy === plan}><CreditCard className="h-4 w-4" /> {busy === plan ? "Starting checkout…" : `Upgrade to ${plan}`}</Button>
                          : <p className="mt-4 text-xs text-zinc-500">{isMember ? "Only owners/admins can change plans." : data.billing_configured ? "Checkout for this plan is not configured (no Stripe price set)." : "Online checkout is not configured on this instance."}</p>
                    )}
                  </div>
                );
              })}
            </div>
          </CardContent></Card>
        </>
      )}
    </>
  );
}
