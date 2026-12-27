"use client";
import * as React from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, Bot, CheckCircle2 } from "lucide-react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, fmtCost, fmtDate, fmtDuration, agentTone, type AgentAnalytics } from "@/lib/api";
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

  React.useEffect(() => {
    const params = new URLSearchParams({ days: String(days) });
    if (customFrom) params.set("date_from", new Date(customFrom).toISOString());
    if (customTo) params.set("date_to", new Date(customTo + "T23:59:59").toISOString());
    api<AgentAnalytics>(`/api/v1/agents/${id}/analytics?${params}`).then(setData).catch((e) => setError(e.message));
  }, [id, days, customFrom, customTo]);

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
