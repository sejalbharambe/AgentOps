"use client";
import * as React from "react";
import Link from "next/link";
import { Activity, AlertTriangle, Bell, Bot, Cable, CheckCircle2, Circle, Coins, Gauge, ListOrdered, Timer, X, XCircle, Zap } from "lucide-react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, fmtCost, fmtDate, fmtDuration, fmtNum, agentTone, type Overview } from "@/lib/api";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Badge, Select, Skeleton } from "@/components/ui/field";
import { EmptyState, ExecutionTable, PageHeader, ProjectSelect, useProjects } from "@/components/shared";

function Metric({ icon: Icon, label, value, sub }: { icon: React.ElementType; label: string; value: string; sub?: string }) {
  return (
    <Card><CardContent className="py-5">
      <div className="flex items-center justify-between"><p className="text-xs font-medium text-zinc-500">{label}</p><Icon className="h-4 w-4 text-zinc-400" /></div>
      <p className="mt-2 text-2xl font-semibold tracking-tight">{value}</p>
      {sub && <p className="mt-1 text-xs text-zinc-500">{sub}</p>}
    </CardContent></Card>
  );
}

export default function DashboardPage() {
  const projects = useProjects();
  const [projectId, setProjectId] = React.useState("");
  const [preset, setPreset] = React.useState("14");
  const [from, setFrom] = React.useState("");
  const [to, setTo] = React.useState("");
  const [data, setData] = React.useState<Overview | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [onboardDismissed, setOnboardDismissed] = React.useState(() => typeof window !== "undefined" && localStorage.getItem("ao_onboard_dismissed") === "1");

  React.useEffect(() => {
    const p = new URLSearchParams();
    if (preset === "custom" && from && to) {
      p.set("date_from", new Date(from).toISOString());
      p.set("date_to", new Date(to + "T23:59:59").toISOString());
    } else {
      p.set("days", preset === "custom" ? "14" : preset);
    }
    if (projectId) p.set("project_id", projectId);
    api<Overview>(`/api/v1/analytics/overview?${p}`).then(setData).catch((e) => setError(e.message));
  }, [projectId, preset, from, to]);

  if (error) return <><PageHeader title="Overview" /><div className="rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div></>;
  if (!data) return <div className="space-y-4"><Skeleton className="h-9 w-48" /><div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-28" />)}</div><Skeleton className="h-72" /></div>;

  const t = data.totals;
  const isEmpty = t.executions === 0;
  const anyExecutionsEver = (data.agents || []).some((a) => (a.execution_count ?? 0) > 0);
  const onboardingSteps = [
    { label: "Create a project", desc: "Projects hold your agents, ingestion keys, and telemetry.", done: projects.length > 0, href: "/connect", cta: "Create one on Connect Agent" },
    { label: "Connect your agent", desc: "Python or JavaScript/TypeScript SDK, plain HTTP, or an OpenTelemetry exporter.", done: (data.agent_count ?? 0) > 0, href: "/connect", cta: "Open connection guide" },
    { label: "Send a test execution", desc: "Run the quickstart or the labelled test event — it appears here seconds later.", done: anyExecutionsEver, href: "/connect", cta: "Send a test event" },
  ];
  const pieData = [{ name: "Success", value: t.success }, { name: "Failed", value: t.failed }, { name: "Running", value: t.running }].filter((d) => d.value > 0);
  const tooltipStyle = { borderRadius: 10, border: "1px solid #e4e4e7", fontSize: 12 };
  const periodLabel = preset === "custom" ? `${from || ""} → ${to || ""}` : `Last ${preset === "1" ? "24 hours" : preset + " days"}`;

  const filters = (
    <div className="flex flex-wrap items-center gap-2">
      <div className="w-40"><Select value={preset} onChange={(e) => setPreset(e.target.value)} aria-label="Period">
        <option value="1">Last 24 hours</option><option value="7">Last 7 days</option><option value="30">Last 30 days</option><option value="14">Last 14 days</option><option value="custom">Custom range</option>
      </Select></div>
      {preset === "custom" && <>
        <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} className="h-9 rounded-lg border border-zinc-300 px-2 text-sm dark:border-zinc-700 dark:bg-zinc-900" aria-label="From date" />
        <input type="date" value={to} onChange={(e) => setTo(e.target.value)} className="h-9 rounded-lg border border-zinc-300 px-2 text-sm dark:border-zinc-700 dark:bg-zinc-900" aria-label="To date" />
      </>}
      <ProjectSelect projects={projects} value={projectId} onChange={setProjectId} />
    </div>
  );

  return (
    <>
      <PageHeader title="Overview" description="Live metrics from executions your agents have sent to AgentOps." action={filters} />

      {onboardingSteps.some((s) => !s.done) && !onboardDismissed && (
        <Card className="mb-6"><CardContent className="py-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold">Get your first agent reporting</h2>
              <p className="mt-0.5 text-xs text-zinc-500">Three steps, all from real account state — each checks off automatically as you complete it.</p>
            </div>
            <button onClick={() => { localStorage.setItem("ao_onboard_dismissed", "1"); setOnboardDismissed(true); }} aria-label="Dismiss getting-started checklist" className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700 dark:hover:bg-zinc-800"><X className="h-4 w-4" /></button>
          </div>
          <ol className="mt-3 grid gap-2 sm:grid-cols-3">
            {onboardingSteps.map((s, i) => (
              <li key={s.label} className={`rounded-xl border px-3.5 py-3 ${s.done ? "border-emerald-200 bg-emerald-50/60 dark:border-emerald-900 dark:bg-emerald-950/30" : "border-zinc-200 dark:border-zinc-800"}`}>
                <p className="flex items-center gap-2 text-sm font-medium">
                  {s.done ? <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" /> : <Circle className="h-4 w-4 shrink-0 text-zinc-300" />}
                  {i + 1}. {s.label}
                </p>
                <p className="mt-1 text-xs leading-relaxed text-zinc-500">{s.desc}</p>
                {!s.done && <Link href={s.href} className="mt-2 inline-block text-xs font-medium underline-offset-2 hover:underline">{s.cta} →</Link>}
              </li>
            ))}
          </ol>
        </CardContent></Card>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Metric icon={Activity} label="Total executions" value={t.executions.toLocaleString()} sub={periodLabel} />
        <Metric icon={CheckCircle2} label="Successful executions" value={t.success.toLocaleString()} sub={t.success_rate != null ? `${t.success_rate}% success rate` : undefined} />
        <Metric icon={XCircle} label="Failed executions" value={t.failed.toLocaleString()} />
        <Metric icon={Timer} label="Average execution time" value={fmtDuration(t.avg_duration_ms)} />
        <Metric icon={Gauge} label="Total token usage" value={t.tokens_available === false ? "Unavailable" : fmtNum(t.total_tokens)} sub={t.total_tokens == null ? "No token data reported yet" : "From model provider usage"} />
        <Metric icon={Coins} label="Estimated AI cost" value={fmtCost(t.estimated_cost)} sub={t.estimated_cost == null ? "Unavailable — no priced usage yet" : "Estimate from list pricing"} />
        <Metric icon={Bot} label="Connected agents" value={String(t.connected_agents ?? data.agent_count)} sub={`${t.active_agents ?? 0} active · ${t.idle_agents ?? 0} idle (recent telemetry)`} />
        <Metric icon={Zap} label="Running now" value={String(t.running)} />
        <Metric icon={Bell} label="Recent alerts" value={String((data.recent_alerts || []).length)} sub={data.recent_alerts?.[0] ? data.recent_alerts[0].title : "No alerts in this period"} />
      </div>

      {!isEmpty && (
        <>
          <div className="mt-4 grid gap-4 xl:grid-cols-2">
            <Card><CardHeader title="Execution volume" description={periodLabel} /><CardContent className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={data.series}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e4e4e7" /><XAxis dataKey="date" tick={{ fontSize: 11 }} tickFormatter={(d: string) => d.slice(5, 16)} /><YAxis allowDecimals={false} tick={{ fontSize: 11 }} width={32} /><Tooltip contentStyle={tooltipStyle} /><Area type="monotone" dataKey="success" stackId="1" stroke="#059669" fill="#05966922" name="Success" /><Area type="monotone" dataKey="failed" stackId="1" stroke="#dc2626" fill="#dc262622" name="Failed" /></AreaChart>
              </ResponsiveContainer></CardContent></Card>

            <Card><CardHeader title="Success vs failure" /><CardContent className="h-64">
              {pieData.length ? (
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart><Pie data={pieData} dataKey="value" nameKey="name" innerRadius={62} outerRadius={90} paddingAngle={2}>
                    {pieData.map((d) => <Cell key={d.name} fill={d.name === "Success" ? "#059669" : d.name === "Failed" ? "#dc2626" : "#d97706"} />)}
                  </Pie><Tooltip contentStyle={tooltipStyle} /></PieChart>
                </ResponsiveContainer>
              ) : <p className="py-16 text-center text-sm text-zinc-500">No completed executions yet.</p>}
            </CardContent></Card>

            <Card><CardHeader title="Duration trend" description="Average execution duration per bucket" /><CardContent className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={data.series}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e4e4e7" /><XAxis dataKey="date" tick={{ fontSize: 11 }} tickFormatter={(d: string) => d.slice(5, 16)} /><YAxis tick={{ fontSize: 11 }} width={44} tickFormatter={(v: number) => v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${v}ms`} /><Tooltip contentStyle={tooltipStyle} formatter={(v: number) => [fmtDuration(v), "Avg duration"]} /><Line type="monotone" dataKey="avg_duration_ms" stroke="#18181b" strokeWidth={2} dot={false} connectNulls /></LineChart>
              </ResponsiveContainer></CardContent></Card>

            <Card><CardHeader title="AI usage & estimated cost" description="Tokens and estimated cost per bucket" /><CardContent className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={data.series}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e4e4e7" /><XAxis dataKey="date" tick={{ fontSize: 11 }} tickFormatter={(d: string) => d.slice(5, 16)} /><YAxis tick={{ fontSize: 11 }} width={48} /><Tooltip contentStyle={tooltipStyle} /><Bar dataKey="tokens" fill="#18181b" radius={[4, 4, 0, 0]} name="Tokens" /></BarChart>
              </ResponsiveContainer>
              <p className="mt-2 text-xs text-zinc-500">Cost (total): <span className="font-medium text-zinc-700 dark:text-zinc-200">{fmtCost(t.estimated_cost)}</span> · estimated from configurable list pricing.</p>
            </CardContent></Card>
          </div>

          <div className="mt-4 grid gap-4 xl:grid-cols-3">
            <Card className="xl:col-span-2"><CardHeader title="Agent performance" description="Per-agent totals for this period" action={<Link href="/compare" className="text-xs font-medium underline-offset-2 hover:underline">Compare agents</Link>} /><CardContent>
              <div className="overflow-x-auto"><table className="w-full text-left text-sm">
                <thead><tr className="border-b border-zinc-100 text-xs text-zinc-500 dark:border-zinc-800"><th className="px-3 py-2.5 font-medium">Agent</th><th className="px-3 py-2.5 font-medium">Executions</th><th className="px-3 py-2.5 font-medium">Success</th><th className="px-3 py-2.5 font-medium">Avg duration</th><th className="px-3 py-2.5 font-medium">Tokens</th><th className="px-3 py-2.5 font-medium">Est. cost</th><th className="px-3 py-2.5 font-medium">Status</th></tr></thead>
                <tbody>{data.agents.slice(0, 10).map((a) => (
                  <tr key={a.id} className="border-b border-zinc-50 last:border-0 dark:border-zinc-800/60">
                    <td className="px-3 py-2.5"><Link href={`/agents/${a.id}`} className="font-medium hover:underline">{a.name}</Link></td>
                    <td className="px-3 py-2.5">{a.execution_count}</td>
                    <td className="px-3 py-2.5">{a.success_rate == null ? "—" : `${a.success_rate}%`}</td>
                    <td className="px-3 py-2.5">{fmtDuration(a.avg_duration_ms)}</td>
                    <td className="px-3 py-2.5">{a.total_tokens == null ? "Unavailable" : a.total_tokens.toLocaleString()}</td>
                    <td className="px-3 py-2.5">{fmtCost(a.estimated_cost)}</td>
                    <td className="px-3 py-2.5"><Badge tone={agentTone(a.status)}>{a.status}</Badge></td>
                  </tr>))}</tbody>
              </table></div>
            </CardContent></Card>
            <div className="space-y-4">
              <Card><CardHeader title="Recent alerts" action={<Link href="/alerts" className="text-xs font-medium underline-offset-2 hover:underline">Notification center</Link>} /><CardContent className="space-y-3">
                {(data.recent_alerts || []).length === 0 ? <p className="text-sm text-zinc-500">No alerts in this period.</p> : (data.recent_alerts || []).slice(0, 5).map((a) => (
                  <Link key={a.id} href="/alerts" className="block">
                    <p className="flex items-center gap-1.5 text-sm font-medium"><Bell className="h-3.5 w-3.5 text-amber-600" />{a.title}</p>
                    <p className="mt-0.5 text-xs text-zinc-500">{a.severity} · {fmtDate(a.created_at)}{a.is_read ? "" : " · unread"}</p>
                  </Link>
                ))}
              </CardContent></Card>
              <Card><CardHeader title="Recent errors" /><CardContent className="space-y-3">
                {data.recent_errors.length === 0 ? <p className="flex items-center gap-2 text-sm text-zinc-500"><CheckCircle2 className="h-4 w-4 text-emerald-600" /> No failed executions.</p> : data.recent_errors.map((e) => (
                  <Link key={e.id} href={`/executions/${e.id}`} className="block">
                    <p className="flex items-center gap-1.5 text-sm font-medium text-red-700 dark:text-red-300"><AlertTriangle className="h-3.5 w-3.5" />{e.agent_name || "Agent"}</p>
                    <p className="mt-0.5 line-clamp-2 text-xs text-zinc-500">{e.error || e.input || "Execution failed"}</p>
                  </Link>
                ))}
              </CardContent></Card>
            </div>
          </div>
          <Card className="mt-4"><CardHeader title="Recent executions" action={<Link href="/executions" className="text-xs font-medium underline-offset-2 hover:underline">View all</Link>} /><ExecutionTable rows={data.recent} /></Card>
        </>
      )}

      {isEmpty && data.agent_count > 0 && (
        <Card><CardHeader title="Connected agents" /><CardContent className="space-y-3">
          {data.agents.map((a) => <div key={a.id} className="flex items-center justify-between"><span className="flex items-center gap-2 text-sm font-medium"><Bot className="h-4 w-4 text-zinc-400" />{a.name}</span><Badge tone={agentTone(a.status)}>{a.status}</Badge></div>)}
          <p className="flex items-center gap-2 pt-1 text-xs text-zinc-500"><ListOrdered className="h-3.5 w-3.5" /> Waiting for the first execution from your agent — run it with the SDK or use “Send test event” in Connect Agent.</p>
        </CardContent></Card>
      )}
    </>
  );
}
