"use client";
import * as React from "react";
import Link from "next/link";
import { Search, Workflow } from "lucide-react";
import { api, fmtCost, fmtDate, fmtDuration, type Agent, type Trace } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge, Input, Select, Skeleton } from "@/components/ui/field";
import { EmptyState, PageHeader, ProjectSelect, StatusBadge, useAgents, useProjects } from "@/components/shared";

export default function TracesPage() {
  const projects = useProjects();
  const [projectId, setProjectId] = React.useState("");
  const agents = useAgents(projectId || undefined);
  const [agentId, setAgentId] = React.useState("");
  const [status, setStatus] = React.useState("");
  const [q, setQ] = React.useState("");
  const [from, setFrom] = React.useState("");
  const [to, setTo] = React.useState("");
  const [rows, setRows] = React.useState<Trace[] | null>(null);
  const [total, setTotal] = React.useState(0);
  const [offset, setOffset] = React.useState(0);
  const [error, setError] = React.useState<string | null>(null);
  const LIMIT = 25;

  const load = React.useCallback(() => {
    const params = new URLSearchParams({ limit: String(LIMIT), offset: String(offset) });
    if (projectId) params.set("project_id", projectId);
    if (agentId) params.set("agent_id", agentId);
    if (status) params.set("status", status);
    if (q) params.set("q", q);
    if (from) params.set("date_from", new Date(from).toISOString());
    if (to) params.set("date_to", new Date(to + "T23:59:59").toISOString());
    api<{ items: Trace[]; total: number }>(`/api/v1/traces?${params}`).then((r) => { setRows(r.items); setTotal(r.total); }).catch((e) => setError(e.message));
  }, [projectId, agentId, status, q, from, to, offset]);
  React.useEffect(load, [load]);
  React.useEffect(() => setOffset(0), [projectId, agentId, status, q, from, to]);

  return (
    <>
      <PageHeader title="Traces" description="One trace per execution, with nested spans for LLM calls, tools and other operations your agent recorded." />
      <div className="mb-4 flex flex-wrap gap-2">
        <div className="relative w-64"><Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-400" /><Input className="pl-9" placeholder="Search name, agent, trace ID…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <ProjectSelect projects={projects} value={projectId} onChange={setProjectId} />
        <div className="w-48"><Select value={agentId} onChange={(e) => setAgentId(e.target.value)}><option value="">All agents</option>{agents.map((a: Agent) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></div>
        <div className="w-40"><Select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Any status</option><option value="success">Success</option><option value="failed">Failed</option><option value="running">Running</option></Select></div>
        <Input type="date" className="w-44" value={from} onChange={(e) => setFrom(e.target.value)} aria-label="From date" />
        <Input type="date" className="w-44" value={to} onChange={(e) => setTo(e.target.value)} aria-label="To date" />
      </div>
      {error && <p className="mb-4 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</p>}
      {!rows ? <Skeleton className="h-80" /> : rows.length === 0 ? (
        <EmptyState icon={Workflow} title="No traces found" description="Traces are created when your agent runs through the AgentOps SDK. Connect an agent and run a task to see its trace here." actionHref="/connect" actionLabel="Connect an agent" />
      ) : (
        <>
          <Card>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[820px] text-left text-sm">
                <thead><tr className="border-b border-zinc-100 text-xs text-zinc-500 dark:border-zinc-800">
                  <th className="px-5 py-3 font-medium">Trace</th><th className="px-3 py-3 font-medium">Agent</th><th className="px-3 py-3 font-medium">Status</th>
                  <th className="px-3 py-3 font-medium">Spans</th><th className="px-3 py-3 font-medium">Duration</th><th className="px-3 py-3 font-medium">Tokens</th>
                  <th className="px-3 py-3 font-medium">Est. cost</th><th className="px-5 py-3 text-right font-medium">Started</th>
                </tr></thead>
                <tbody>
                  {rows.map((t) => (
                    <tr key={t.id} className="border-b border-zinc-50 last:border-0 hover:bg-zinc-50 dark:border-zinc-800/60 dark:hover:bg-zinc-800/40">
                      <td className="px-5 py-3"><Link href={`/traces/${t.id}`} className="font-medium hover:underline">{t.name}</Link><span className="block font-mono text-[10px] text-zinc-400">{t.id.slice(0, 8)}…</span></td>
                      <td className="px-3 py-3 text-zinc-600 dark:text-zinc-300">{t.agent_name || "Unknown"}</td>
                      <td className="px-3 py-3"><StatusBadge status={t.status} /></td>
                      <td className="px-3 py-3 text-zinc-600 dark:text-zinc-300">{t.span_count ?? 0} <span className="text-xs text-zinc-400">({t.llm_spans ?? 0} LLM · {t.tool_spans ?? 0} tool{t.failed_spans ? ` · ${t.failed_spans} failed` : ""})</span></td>
                      <td className="px-3 py-3 text-zinc-600 dark:text-zinc-300">{fmtDuration(t.duration_ms)}</td>
                      <td className="px-3 py-3 text-zinc-600 dark:text-zinc-300">{t.total_tokens == null ? "Unavailable" : t.total_tokens.toLocaleString()}</td>
                      <td className="px-3 py-3 text-zinc-600 dark:text-zinc-300">{fmtCost(t.estimated_cost)}</td>
                      <td className="px-5 py-3 text-right text-zinc-500">{fmtDate(t.started_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          <div className="mt-4 flex items-center justify-between">
            <p className="text-sm text-zinc-500">{total} traces · showing {offset + 1}–{Math.min(offset + LIMIT, total)}</p>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - LIMIT))}>Previous</Button>
              <Button variant="outline" size="sm" disabled={offset + LIMIT >= total} onClick={() => setOffset(offset + LIMIT)}>Next</Button>
            </div>
          </div>
        </>
      )}
    </>
  );
}
