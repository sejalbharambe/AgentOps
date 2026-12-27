"use client";
import * as React from "react";
import Link from "next/link";
import { Coins, PiggyBank } from "lucide-react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, fmtCost, fmtDate, fmtDuration, type Agent, type CostIntelligence } from "@/lib/api";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Badge, Select, Skeleton } from "@/components/ui/field";
import { PageHeader } from "@/components/shared";

export default function CostIntelligencePage() {
  const [agents, setAgents] = React.useState<Agent[]>([]);
  const [data, setData] = React.useState<CostIntelligence | null>(null);
  const [days, setDays] = React.useState(30);
  const [agentId, setAgentId] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => { api<Agent[]>("/api/v1/agents").then(setAgents).catch(() => {}); }, []);
  React.useEffect(() => {
    const p = new URLSearchParams({ days: String(days) });
    if (agentId) p.set("agent_id", agentId);
    api<CostIntelligence>(`/api/v1/analytics/cost-intelligence?${p}`).then(setData).catch((e) => setError(e.message));
  }, [days, agentId]);

  const tooltipStyle = { borderRadius: 10, border: "1px solid #e4e4e7", fontSize: 12 };

  return (
    <>
      <PageHeader title="Cost Intelligence" description="Estimated spend from your actual recorded token usage and configured list pricing. Unpriced models are counted as unpriced — their cost is never invented."
        action={<div className="flex flex-wrap items-center gap-2">
          <div className="w-48"><Select value={agentId} onChange={(e) => setAgentId(e.target.value)} aria-label="Agent">
            <option value="">All agents</option>{agents.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </Select></div>
          <div className="w-36"><Select value={String(days)} onChange={(e) => setDays(Number(e.target.value))} aria-label="Period">
            <option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option>
          </Select></div>
        </div>} />
      {error && <p className="mb-4 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</p>}
      {!data ? <Skeleton className="h-96" /> : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {[
              { l: "Total estimated cost", v: fmtCost(data.totals.estimated_cost), sub: `${data.totals.priced_executions} priced executions` },
              { l: "Executions", v: data.totals.executions.toLocaleString(), sub: `${data.totals.unpriced_executions} unpriced (cost unavailable)` },
              { l: "Reported tokens", v: data.totals.total_tokens == null ? "Unavailable" : data.totals.total_tokens.toLocaleString(), sub: "Prompt + completion, as reported" },
              { l: "Avg cost / priced execution", v: fmtCost(data.totals.avg_cost_per_priced_execution), sub: "Mean over priced executions" },
              { l: "Cost spread / execution", v: fmtCost(data.totals.estimated_cost_spread_per_execution), sub: "Total cost ÷ all executions" },
            ].map((m) => (
              <Card key={m.l}><CardContent className="py-5"><p className="text-xs text-zinc-500">{m.l}</p><p className="mt-1.5 text-lg font-semibold">{m.v}</p><p className="mt-0.5 text-xs text-zinc-500">{m.sub}</p></CardContent></Card>
            ))}
          </div>
          <p className="mt-2 text-xs text-zinc-500">{data.note}</p>

          {data.recommendations.length > 0 && (
            <Card className="mt-4"><CardHeader title="Optimization opportunities" description="Each item shows its measured evidence. Savings are shown only when a defensible calculation exists, and always labelled by kind." /><CardContent className="space-y-3">
              {data.recommendations.map((r, i) => (
                <div key={i} className="rounded-xl border border-zinc-200 px-4 py-3 dark:border-zinc-800">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="font-medium">{r.title}</p>
                    {r.potential_savings_usd != null && (
                      <Badge tone="green">{r.savings_kind === "failed_spend_upper_bound" ? "measured spend on failures (upper bound)" : "estimated saving at same token counts"}: {fmtCost(r.potential_savings_usd)}</Badge>
                    )}
                  </div>
                  <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-300">{r.detail}</p>
                  <p className="mt-1 text-xs text-zinc-500">
                    {r.agent_name && r.agent_id ? <Link className="underline-offset-2 hover:underline" href={`/agents/${r.agent_id}`}>{r.agent_name}</Link> : r.agent_name}
                    {" · "}{Object.entries(r.measured).map(([k, v]) => `${k}: ${typeof v === "number" ? v.toLocaleString(undefined, { maximumFractionDigits: 4 }) : String(v)}`).join(" · ")}
                  </p>
                </div>
              ))}
            </CardContent></Card>
          )}

          <div className="mt-4 grid gap-4 xl:grid-cols-2">
            <Card><CardHeader title="Daily estimated cost" /><CardContent className="h-56">
              <ResponsiveContainer width="100%" height="100%"><BarChart data={data.series}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e4e4e7" /><XAxis dataKey="date" tick={{ fontSize: 11 }} tickFormatter={(d: string) => d.slice(5)} /><YAxis tick={{ fontSize: 11 }} width={52} tickFormatter={(v: number) => `$${v}`} /><Tooltip contentStyle={tooltipStyle} formatter={(v: number) => [fmtCost(v), "Estimated cost"]} /><Bar dataKey="estimated_cost" fill="#18181b" radius={[4, 4, 0, 0]} /></BarChart></ResponsiveContainer>
            </CardContent></Card>
            <Card><CardHeader title="Cost per agent" /><CardContent>
              {data.per_agent.length === 0 ? <p className="text-sm text-zinc-500">No executions in this period.</p> : (
                <ul className="divide-y divide-zinc-100 text-sm dark:divide-zinc-800">
                  {data.per_agent.map((a) => (
                    <li key={a.agent_id || a.agent_name} className="flex items-center justify-between gap-3 py-2">
                      <span className="min-w-0">{a.agent_id ? <Link className="font-medium underline-offset-2 hover:underline" href={`/agents/${a.agent_id}`}>{a.agent_name}</Link> : a.agent_name}
                        <span className="block text-xs text-zinc-500">{a.executions} exec · {a.priced_executions} priced · {a.tokens == null ? "tokens unavailable" : `${a.tokens.toLocaleString()} tok`}{a.failed_estimated_cost != null ? ` · failed ${fmtCost(a.failed_estimated_cost)}` : ""}</span></span>
                      <span className="text-right"><span className="font-medium">{fmtCost(a.estimated_cost)}</span><span className="block text-xs text-zinc-500">avg {fmtCost(a.avg_cost_per_priced_execution)}/priced exec</span></span>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent></Card>
          </div>

          <div className="mt-4 grid gap-4 xl:grid-cols-3">
            <Card><CardHeader title="Cost per model" description="Priced models only — unpriced models never appear here with invented costs." /><CardContent>
              {data.per_model.length === 0 ? <p className="text-sm text-zinc-500">No priced model usage in this period.</p> : (
                <ul className="divide-y divide-zinc-100 text-sm dark:divide-zinc-800">
                  {data.per_model.map((m) => (
                    <li key={m.model} className="flex items-center justify-between gap-3 py-2">
                      <span className="min-w-0"><span className="font-medium">{m.model}</span><span className="block text-xs text-zinc-500">{m.executions} exec · {m.total_tokens.toLocaleString()} tok</span></span>
                      <span className="text-right"><span className="font-medium">{fmtCost(m.estimated_cost)}</span><span className="block text-xs text-zinc-500">avg {fmtCost(m.avg_cost_per_execution)}/exec</span></span>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent></Card>
            <Card><CardHeader title="Cost per LLM operation" description="Grouped by agent, model, and operation name." /><CardContent>
              {data.llm_operations.length === 0 ? <p className="text-sm text-zinc-500">No LLM span usage recorded.</p> : (
                <ul className="divide-y divide-zinc-100 text-sm dark:divide-zinc-800">
                  {data.llm_operations.slice(0, 8).map((o, i) => (
                    <li key={i} className="flex items-center justify-between gap-3 py-2">
                      <span className="min-w-0"><span className="font-medium">{o.operation}</span><span className="block text-xs text-zinc-500">{o.agent_name} · {o.model} · {o.calls} calls</span></span>
                      <span className="text-right"><span className="font-medium">{fmtCost(o.estimated_cost)}</span><span className="block text-xs text-zinc-500">avg {fmtCost(o.avg_cost_per_call)}/call</span></span>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent></Card>
            <Card><CardHeader title="Most expensive traces & spans" /><CardContent className="space-y-4">
              <div>
                <p className="mb-1 text-xs font-medium text-zinc-500">Traces</p>
                {data.expensive_traces.length === 0 ? <p className="text-sm text-zinc-500">None priced in this period.</p> : data.expensive_traces.slice(0, 5).map((t) => (
                  <Link key={t.trace_id} href={`/traces/${t.trace_id}`} className="flex items-center justify-between gap-2 py-1 text-sm">
                    <span className="min-w-0 truncate">{t.name} <span className="text-xs text-zinc-500">· {t.agent_name} · {fmtDate(t.started_at)} · {fmtDuration(t.duration_ms)}</span></span>
                    <span className="font-medium">{fmtCost(t.estimated_cost)}</span>
                  </Link>
                ))}
              </div>
              <div>
                <p className="mb-1 flex items-center gap-1 text-xs font-medium text-zinc-500"><PiggyBank className="h-3.5 w-3.5" /> Spans</p>
                {data.expensive_spans.length === 0 ? <p className="text-sm text-zinc-500">None priced in this period.</p> : data.expensive_spans.slice(0, 5).map((s) => (
                  <Link key={s.span_id} href={`/traces/${s.trace_id}`} className="flex items-center justify-between gap-2 py-1 text-sm">
                    <span className="min-w-0 truncate">{s.name} <span className="text-xs text-zinc-500">· {s.model || s.span_type} · {s.agent_name}</span></span>
                    <span className="font-medium">{fmtCost(s.estimated_cost)}</span>
                  </Link>
                ))}
              </div>
              <p className="flex items-center gap-1.5 text-xs text-zinc-500"><Coins className="h-3.5 w-3.5" /> Window {fmtDate(data.window.from)} → {fmtDate(data.window.to)}</p>
            </CardContent></Card>
          </div>
        </>
      )}
    </>
  );
}
