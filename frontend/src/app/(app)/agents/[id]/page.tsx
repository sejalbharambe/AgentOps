"use client";
import * as React from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, Bot, CheckCircle2, HeartPulse, Lightbulb, TriangleAlert } from "lucide-react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, fmtCost, fmtDate, fmtDuration, agentTone, type AgentAnalytics, type AgentHealth, type AnomalyItem, type InsightItem, type TrendsData } from "@/lib/api";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Badge, Skeleton, Select } from "@/components/ui/field";
import { Button } from "@/components/ui/button";
import { ExecutionTable, PageHeader } from "@/components/shared";

export default function AgentDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [data, setData] = React.useState<AgentAnalytics | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [days, setDays] = React.useState(14);
  const [customFrom, setCustomFrom] = React.useState("");
  const [customTo, setCustomTo] = React.useState("");

  const [health, setHealth] = React.useState<AgentHealth | null>(null);
  const [agentAnomalies, setAgentAnomalies] = React.useState<AnomalyItem[]>([]);
  const [agentInsights, setAgentInsights] = React.useState<InsightItem[]>([]);
  const [trends, setTrends] = React.useState<TrendsData | null>(null);

  React.useEffect(() => {
    const params = new URLSearchParams({ days: String(days) });
    if (customFrom) params.set("date_from", new Date(customFrom).toISOString());
    if (customTo) params.set("date_to", new Date(customTo + "T23:59:59").toISOString());
    api<AgentAnalytics>(`/api/v1/agents/${id}/analytics?${params}`).then(setData).catch((e) => setError(e.message));
  }, [id, days, customFrom, customTo]);

  React.useEffect(() => {
    api<AgentHealth>(`/api/v1/agents/${id}/health`).then(setHealth).catch(() => {});
    api<{ items: AnomalyItem[] }>(`/api/v1/anomalies?agent_id=${id}&status=open&limit=5`).then((r) => setAgentAnomalies(r.items)).catch(() => {});
    api<{ items: InsightItem[] }>(`/api/v1/insights?agent_id=${id}&status=open&limit=5`).then((r) => setAgentInsights(r.items)).catch(() => {});
    api<TrendsData>(`/api/v1/analytics/trends?range=7d&agent_id=${id}`).then(setTrends).catch(() => {});
  }, [id]);

  if (error) return <p className="rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</p>;
  if (!data) return <Skeleton className="h-96" />;
  const { agent, stats } = data;
  const tooltipStyle = { borderRadius: 10, border: "1px solid #e4e4e7", fontSize: 12 };
  const modelData = data.models.map((m) => ({ name: m.model, executions: m.executions }));

  const del = async () => {
    if (!confirm(`Delete agent “${agent.name}”? Its executions will be removed.`)) return;
    await api(`/api/v1/agents/${agent.id}`, { method: "DELETE" }); window.location.href = "/agents";
  };

  return (
    <>
      <Link href="/agents" className="mb-4 inline-flex items-center gap-1 text-sm text-zinc-500 hover:text-zinc-900 dark:hover:text-white"><ArrowLeft className="h-4 w-4" /> All agents</Link>
      <PageHeader title={agent.name} description={agent.description || "No description provided."}
        action={<div className="flex flex-wrap items-center gap-2">
          <Badge tone={agentTone(agent.status)}>{agent.status}</Badge>
          <div className="w-36"><Select value={String(days)} onChange={(e) => { setDays(Number(e.target.value)); setCustomFrom(""); setCustomTo(""); }} aria-label="Period">
            <option value={7}>Last 7 days</option><option value={14}>Last 14 days</option><option value={30}>Last 30 days</option>
          </Select></div>
          <input type="date" value={customFrom} onChange={(e) => setCustomFrom(e.target.value)} className="h-9 rounded-lg border border-zinc-300 px-2 text-sm dark:border-zinc-700 dark:bg-zinc-900" aria-label="From" />
          <input type="date" value={customTo} onChange={(e) => setCustomTo(e.target.value)} className="h-9 rounded-lg border border-zinc-300 px-2 text-sm dark:border-zinc-700 dark:bg-zinc-900" aria-label="To" />
          <Button variant="destructive" size="sm" onClick={del}>Delete agent</Button>
        </div>} />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[
          { l: "Executions (period)", v: String(stats.executions), sub: `${stats.successful_executions} succeeded · ${stats.failed_executions} failed` },
          { l: "Success rate", v: stats.success_rate == null ? "—" : `${stats.success_rate}%`, sub: `All-time: ${agent.execution_count} executions` },
          { l: "Avg duration", v: fmtDuration(stats.avg_duration_ms), sub: `Framework: ${agent.framework} · ${agent.integration_type || "custom"}` },
          { l: "Tokens / est. cost", v: stats.total_tokens == null ? "Unavailable" : stats.total_tokens.toLocaleString(), sub: fmtCost(stats.estimated_cost) },
        ].map((m) => (
          <Card key={m.l}><CardContent className="py-5"><p className="flex items-center gap-1.5 text-xs text-zinc-500"><Bot className="h-3.5 w-3.5" />{m.l}</p><p className="mt-1.5 text-lg font-semibold">{m.v}</p><p className="mt-0.5 text-xs text-zinc-500">{m.sub}</p></CardContent></Card>
        ))}
      </div>
      <p className="mt-2 text-xs text-zinc-500">Created {fmtDate(agent.created_at)} · latest activity {fmtDate(agent.last_seen_at)} · period {data.period.from ? fmtDate(data.period.from) : ""} → {data.period.to ? fmtDate(data.period.to) : ""}. All values from recorded executions in the selected period.</p>

      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <Card><CardHeader title="Agent health" description="Deterministic score from measured factors — never an AI guess." action={<HeartPulse className="h-4 w-4 text-zinc-400" />} /><CardContent>
          {!health ? <Skeleton className="h-32" /> : health.health.status !== "scored" ? (
            <div>
              <p className="text-lg font-semibold">Insufficient data</p>
              <p className="mt-1 text-sm text-zinc-500">Only {health.health.sample_size} executions in the scoring window. A reliable score needs more telemetry, so no number is shown rather than penalising a quiet agent.</p>
            </div>
          ) : (
            <div>
              <div className="flex items-baseline gap-2">
                <span className="text-3xl font-semibold">{(health.health.score ?? 0)}</span>
                <span className="text-sm text-zinc-500">/ 100 · {health.health.sample_size} executions</span>
                <Badge tone={(health.health.score ?? 0) >= 80 ? "green" : (health.health.score ?? 0) >= 50 ? "amber" : "red"}>{(health.health.score ?? 0) >= 80 ? "healthy" : (health.health.score ?? 0) >= 50 ? "watch" : "at risk"}</Badge>
              </div>
              <div className="mt-3 h-2 overflow-hidden rounded-full bg-zinc-100 dark:bg-zinc-800"><div className={`h-full rounded-full ${(health.health.score ?? 0) >= 80 ? "bg-emerald-500" : (health.health.score ?? 0) >= 50 ? "bg-amber-500" : "bg-red-500"}`} style={{ width: `${(health.health.score ?? 0)}%` }} /></div>
              <ul className="mt-3 space-y-2">
                {health.health.factors.map((f) => (
                  <li key={f.name} className="text-xs">
                    <div className="flex items-center justify-between"><span className="font-medium">{f.name.replaceAll("_", " ")} <span className="font-normal text-zinc-400">(weight {f.weight})</span></span>
                      <span>{f.score == null ? <Badge tone="zinc">excluded · insufficient data</Badge> : <span className="font-semibold">{f.score}</span>}</span></div>
                    <p className="mt-0.5 text-zinc-500">{f.note}</p>
                  </li>
                ))}
              </ul>
              <p className="mt-3 text-xs text-zinc-500">{health.health.method}</p>
              {health.snapshots.length > 1 && (
                <p className="mt-2 text-xs text-zinc-500">Score history: {health.snapshots.map((s) => `${fmtDate(s.created_at)} → ${s.score ?? "—"}`).join(" · ")}</p>
              )}
            </div>
          )}
        </CardContent></Card>

        <Card><CardHeader title="Recent anomalies" description="Vs this agent's own baseline" action={<Link href={`/anomalies?agent_id=${agent.id}`} className="text-xs font-medium underline-offset-2 hover:underline">View all</Link>} /><CardContent className="space-y-3">
          {agentAnomalies.length === 0 ? <p className="flex items-center gap-2 text-sm text-zinc-500"><CheckCircle2 className="h-4 w-4 text-emerald-600" /> No open anomalies for this agent.</p> : agentAnomalies.map((a) => (
            <Link key={a.id} href={`/anomalies?agent_id=${agent.id}`} className="block">
              <p className="flex items-center gap-2 text-sm font-medium"><TriangleAlert className="h-3.5 w-3.5 shrink-0 text-amber-600" />{a.title}</p>
              <p className="mt-0.5 line-clamp-2 text-xs text-zinc-500">{a.explanation} · {fmtDate(a.detected_at)}</p>
            </Link>
          ))}
        </CardContent></Card>

        <Card><CardHeader title="Recent insights" description="With measured evidence" action={<Link href={`/insights?agent_id=${agent.id}`} className="text-xs font-medium underline-offset-2 hover:underline">View all</Link>} /><CardContent className="space-y-3">
          {agentInsights.length === 0 ? <p className="flex items-center gap-2 text-sm text-zinc-500"><Lightbulb className="h-4 w-4 text-zinc-400" /> No open insights for this agent yet.</p> : agentInsights.map((ins) => (
            <Link key={ins.id} href={`/insights?agent_id=${agent.id}`} className="block">
              <p className="text-sm font-medium">{ins.title} <Badge tone={ins.kind === "estimate" ? "blue" : "green"}>{ins.kind}</Badge></p>
              <p className="mt-0.5 line-clamp-2 text-xs text-zinc-500">{ins.summary}</p>
            </Link>
          ))}
        </CardContent></Card>
      </div>

      {trends && (
        <Card className="mt-4"><CardHeader title="Historical comparison (last 7 days vs previous 7 days)" description="Equal-length windows. Metrics without enough previous-window samples show their reason instead of a misleading delta." /><CardContent>
          <div className="overflow-x-auto"><table className="w-full text-sm">
            <thead><tr className="text-left text-xs text-zinc-500"><th className="pb-2 pr-4 font-medium">Metric</th><th className="pb-2 pr-4 font-medium">Current</th><th className="pb-2 pr-4 font-medium">Previous</th><th className="pb-2 font-medium">Change</th></tr></thead>
            <tbody>
              {Object.entries(trends.comparison).map(([k, m]) => (
                <tr key={k} className="border-t border-zinc-100 dark:border-zinc-800">
                  <td className="py-2 pr-4 font-medium">{k.replaceAll("_", " ")}</td>
                  <td className="py-2 pr-4">{m.current == null ? "—" : m.current.toLocaleString(undefined, { maximumFractionDigits: 2 })}</td>
                  <td className="py-2 pr-4">{m.previous == null ? "—" : m.previous.toLocaleString(undefined, { maximumFractionDigits: 2 })}</td>
                  <td className="py-2">{m.available && m.delta_pct != null ? <span className={m.delta_pct > 0 ? "text-red-600 dark:text-red-400" : "text-emerald-600 dark:text-emerald-400"}>{m.delta_pct > 0 ? "+" : ""}{m.delta_pct}%</span> : <span className="text-xs text-zinc-500">{m.reason || "comparison unavailable"}</span>}</td>
                </tr>
              ))}
            </tbody>
          </table></div>
          {trends.health_trend_note && <p className="mt-2 text-xs text-zinc-500">{trends.health_trend_note}</p>}
          {trends.anomaly_history && trends.anomaly_history.length > 0 && (
            <p className="mt-2 text-xs text-zinc-500">Anomalies in window: {trends.anomaly_history.map((a) => `${a.title} (${fmtDate(a.detected_at)})`).join(" · ")}</p>
          )}
        </CardContent></Card>
      )}

      <div className="mt-4 grid gap-4 xl:grid-cols-2">
        <Card><CardHeader title="Execution volume" description="Success vs failure per day" /><CardContent className="h-64">
          <ResponsiveContainer width="100%" height="100%"><AreaChart data={data.series}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e4e4e7" /><XAxis dataKey="date" tick={{ fontSize: 11 }} tickFormatter={(d: string) => d.slice(5)} /><YAxis allowDecimals={false} tick={{ fontSize: 11 }} width={32} /><Tooltip contentStyle={tooltipStyle} /><Area type="monotone" dataKey="success" stackId="1" stroke="#059669" fill="#05966922" name="Success" /><Area type="monotone" dataKey="failed" stackId="1" stroke="#dc2626" fill="#dc262622" name="Failed" /></AreaChart></ResponsiveContainer>
        </CardContent></Card>
        <Card><CardHeader title="Average duration trend" /><CardContent className="h-64">
          <ResponsiveContainer width="100%" height="100%"><LineChart data={data.series}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e4e4e7" /><XAxis dataKey="date" tick={{ fontSize: 11 }} tickFormatter={(d: string) => d.slice(5)} /><YAxis tick={{ fontSize: 11 }} width={44} tickFormatter={(v: number) => v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${v}ms`} /><Tooltip contentStyle={tooltipStyle} formatter={(v: number) => [fmtDuration(v), "Avg duration"]} /><Line type="monotone" dataKey="avg_duration_ms" stroke="#18181b" strokeWidth={2} dot={false} connectNulls /></LineChart></ResponsiveContainer>
        </CardContent></Card>
        <Card><CardHeader title="Token consumption" /><CardContent className="h-64">
          <ResponsiveContainer width="100%" height="100%"><BarChart data={data.series}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e4e4e7" /><XAxis dataKey="date" tick={{ fontSize: 11 }} tickFormatter={(d: string) => d.slice(5)} /><YAxis tick={{ fontSize: 11 }} width={48} /><Tooltip contentStyle={tooltipStyle} /><Bar dataKey="tokens" fill="#18181b" radius={[4, 4, 0, 0]} name="Tokens" /></BarChart></ResponsiveContainer>
        </CardContent></Card>
        <Card><CardHeader title="Model usage" description="Executions by model in this period" /><CardContent className="h-64">
          {modelData.length ? (
            <ResponsiveContainer width="100%" height="100%"><PieChart><Pie data={modelData} dataKey="executions" nameKey="name" innerRadius={55} outerRadius={85} paddingAngle={2}>
              {modelData.map((_, i) => <Cell key={i} fill={["#18181b", "#059669", "#d97706", "#0284c7", "#7c3aed", "#db2777"][i % 6]} />)}
            </Pie><Tooltip contentStyle={tooltipStyle} /></PieChart></ResponsiveContainer>
          ) : <p className="py-16 text-center text-sm text-zinc-500">No executions in this period.</p>}
        </CardContent></Card>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2"><CardHeader title="Recent executions" action={<Link href={`/executions?agent_id=${agent.id}`} className="text-xs font-medium underline-offset-2 hover:underline">View all</Link>} /><ExecutionTable rows={data.recent_executions} showAgent={false} /></Card>
        <Card><CardHeader title="Recent errors" /><CardContent className="space-y-3">
          {data.recent_errors.length === 0 ? <p className="flex items-center gap-2 text-sm text-zinc-500"><CheckCircle2 className="h-4 w-4 text-emerald-600" /> No failed executions in this period.</p> : data.recent_errors.map((e) => (
            <Link key={e.id} href={`/executions/${e.id}`} className="block"><p className="line-clamp-2 text-sm font-medium text-red-700 dark:text-red-300">{e.error || "Execution failed"}</p><p className="text-xs text-zinc-500">{fmtDate(e.started_at)} · {fmtDuration(e.duration_ms)}</p></Link>
          ))}
          <div className="border-t border-zinc-100 pt-3 dark:border-zinc-800">
            <p className="text-xs font-medium text-zinc-500">Model detail</p>
            {data.models.map((m) => <p key={m.model} className="mt-1 flex justify-between text-xs"><span>{m.model}</span><span>{m.executions} exec · {m.tokens == null ? "tokens unavailable" : `${m.tokens.toLocaleString()} tok`} · {fmtCost(m.estimated_cost)}</span></p>)}
          </div>
        </CardContent></Card>
      </div>
    </>
  );
}
