"use client";
import * as React from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, fmtCost, fmtDuration, type Agent, type AgentAnalytics } from "@/lib/api";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Select, Skeleton } from "@/components/ui/field";
import { PageHeader, useAgents } from "@/components/shared";

interface CompareItem { agent: Agent; stats: AgentAnalytics["stats"] }

export default function ComparePage() {
  const agents = useAgents();
  const [selected, setSelected] = React.useState<string[]>([]);
  const [days, setDays] = React.useState(14);
  const [items, setItems] = React.useState<CompareItem[] | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  const toggle = (id: string) => setSelected((prev) => prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id].slice(0, 10));

  const run = async () => {
    if (selected.length < 2) return;
    setBusy(true); setError(null);
    try {
      const r = await api<{ items: CompareItem[] }>(`/api/v1/analytics/agents/compare?agent_ids=${selected.join(",")}&days=${days}`);
      setItems(r.items);
    } catch (e) { setError(e instanceof Error ? e.message : "Comparison failed."); } finally { setBusy(false); }
  };

  const chartData = (items || []).map((i) => ({
    name: i.agent.name.length > 18 ? i.agent.name.slice(0, 18) + "…" : i.agent.name,
    success_rate: i.stats.success_rate ?? 0, executions: i.stats.executions,
  }));

  return (
    <>
      <PageHeader title="Compare agents" description="Side-by-side performance for agents in your projects, from real recorded executions." />
      <Card className="mb-4"><CardContent className="py-5">
        <div className="flex flex-wrap items-end gap-4">
          <div className="w-44"><label className="mb-1.5 block text-xs font-medium text-zinc-600 dark:text-zinc-300">Period</label>
            <Select value={String(days)} onChange={(e) => setDays(Number(e.target.value))}><option value={7}>Last 7 days</option><option value={14}>Last 14 days</option><option value={30}>Last 30 days</option></Select></div>
          <Button onClick={run} disabled={busy || selected.length < 2}>{busy ? "Comparing…" : `Compare ${selected.length} agent${selected.length === 1 ? "" : "s"}`}</Button>
          <p className="text-xs text-zinc-500">Select at least 2 agents (max 10). Values marked “Unavailable” had no reported token usage or configured pricing in this period — they are never borrowed from another agent.</p>
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          {agents.map((a) => (
            <button key={a.id} onClick={() => toggle(a.id)} className={`rounded-full border px-3 py-1.5 text-sm ${selected.includes(a.id) ? "border-zinc-900 bg-zinc-900 text-white dark:border-white dark:bg-white dark:text-zinc-900" : "border-zinc-300 hover:bg-zinc-50 dark:border-zinc-700 dark:hover:bg-zinc-800"}`}>{a.name}</button>
          ))}
          {agents.length === 0 && <p className="text-sm text-zinc-500">No agents registered yet.</p>}
        </div>
      </CardContent></Card>
      {error && <p className="mb-4 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</p>}

      {!items ? <Skeleton className="h-64" /> : (
        <>
          <div className="grid gap-4 xl:grid-cols-2">
            <Card><CardHeader title="Success rate %" /><CardContent className="h-64">
              <ResponsiveContainer width="100%" height="100%"><BarChart data={chartData}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e4e4e7" /><XAxis dataKey="name" tick={{ fontSize: 11 }} /><YAxis domain={[0, 100]} tick={{ fontSize: 11 }} width={36} /><Tooltip /><Bar dataKey="success_rate" fill="#059669" radius={[4, 4, 0, 0]} name="Success rate %" /></BarChart></ResponsiveContainer>
            </CardContent></Card>
            <Card><CardHeader title="Executions" /><CardContent className="h-64">
              <ResponsiveContainer width="100%" height="100%"><BarChart data={chartData}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e4e4e7" /><XAxis dataKey="name" tick={{ fontSize: 11 }} /><YAxis allowDecimals={false} tick={{ fontSize: 11 }} width={36} /><Tooltip /><Bar dataKey="executions" fill="#18181b" radius={[4, 4, 0, 0]} name="Executions" /></BarChart></ResponsiveContainer>
            </CardContent></Card>
          </div>
          <Card className="mt-4"><CardHeader title="Comparison table" description={`Last ${days} days`} /><CardContent>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] text-left text-sm">
                <thead><tr className="border-b border-zinc-100 text-xs text-zinc-500 dark:border-zinc-800">
                  <th className="px-3 py-3 font-medium">Agent</th><th className="px-3 py-3 font-medium">Executions</th><th className="px-3 py-3 font-medium">Success rate</th>
                  <th className="px-3 py-3 font-medium">Failure rate</th><th className="px-3 py-3 font-medium">Avg duration</th><th className="px-3 py-3 font-medium">Tokens</th><th className="px-3 py-3 font-medium">Est. cost</th>
                </tr></thead>
                <tbody>
                  {items.map((i) => (
                    <tr key={i.agent.id} className="border-b border-zinc-50 last:border-0 dark:border-zinc-800/60">
                      <td className="px-3 py-3 font-medium">{i.agent.name}</td>
                      <td className="px-3 py-3">{i.stats.executions}</td>
                      <td className="px-3 py-3">{i.stats.success_rate == null ? "Unavailable" : `${i.stats.success_rate}%`}</td>
                      <td className="px-3 py-3">{i.stats.failure_rate == null ? "Unavailable" : `${i.stats.failure_rate}%`}</td>
                      <td className="px-3 py-3">{fmtDuration(i.stats.avg_duration_ms)}</td>
                      <td className="px-3 py-3">{i.stats.total_tokens == null ? "Unavailable" : i.stats.total_tokens.toLocaleString()}</td>
                      <td className="px-3 py-3">{fmtCost(i.stats.estimated_cost)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent></Card>
        </>
      )}
    </>
  );
}
