"use client";
import * as React from "react";
import Link from "next/link";

import { ListOrdered, Search } from "lucide-react";
import { api, fmtCost, fmtDate, fmtDuration, truncate, type Agent, type Execution } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input, Select, Skeleton } from "@/components/ui/field";
import { EmptyState, PageHeader, ProjectSelect, StatusBadge, useAgents, useProjects } from "@/components/shared";

export default function ExecutionsPage() {
  const projects = useProjects();
  const [projectId, setProjectId] = React.useState("");
  const agents = useAgents(projectId || undefined);
  const [agentId, setAgentId] = React.useState("");
  React.useEffect(() => {
    const fromUrl = new URLSearchParams(window.location.search).get("agent_id");
    if (fromUrl) setAgentId(fromUrl);
  }, []);
  const [status, setStatus] = React.useState("");
  const [q, setQ] = React.useState("");
  const [from, setFrom] = React.useState("");
  const [to, setTo] = React.useState("");
  const [traceId, setTraceId] = React.useState("");
  const [model, setModel] = React.useState("");
  const [spanType, setSpanType] = React.useState("");
  const [hasError, setHasError] = React.useState("");
  const [rows, setRows] = React.useState<Execution[] | null>(null);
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
    if (traceId) params.set("trace_id", traceId);
    if (model) params.set("model", model);
    if (spanType) params.set("span_type", spanType);
    if (hasError) params.set("has_error", hasError);
    api<{ items: Execution[]; total: number }>(`/api/v1/executions?${params}`).then((r) => { setRows(r.items); setTotal(r.total); }).catch((e) => setError(e.message));
  }, [projectId, agentId, status, q, from, to, traceId, model, spanType, hasError, offset]);
  React.useEffect(load, [load]);
  React.useEffect(() => setOffset(0), [projectId, agentId, status, q, from, to, traceId, model, spanType, hasError]);

  return (
    <>
      <PageHeader title="Executions" description="Searchable history of every execution your agents have sent." />
      <div className="mb-4 flex flex-wrap gap-2">
        <div className="relative w-64"><Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-400" /><Input className="pl-9" placeholder="Search input, output, model, execution ID…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <ProjectSelect projects={projects} value={projectId} onChange={setProjectId} />
        <div className="w-48"><Select value={agentId} onChange={(e) => setAgentId(e.target.value)}><option value="">All agents</option>{agents.map((a: Agent) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></div>
        <div className="w-40"><Select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Any status</option><option value="success">Success</option><option value="failed">Failed</option><option value="running">Running</option></Select></div>
        <Input type="date" className="w-44" value={from} onChange={(e) => setFrom(e.target.value)} aria-label="From date" />
        <Input type="date" className="w-44" value={to} onChange={(e) => setTo(e.target.value)} aria-label="To date" />
        <Input className="w-56 font-mono text-xs" placeholder="Trace ID" value={traceId} onChange={(e) => setTraceId(e.target.value)} aria-label="Trace ID" />
        <Input className="w-44" placeholder="Model (e.g. gpt-4o)" value={model} onChange={(e) => setModel(e.target.value)} aria-label="Model" />
        <div className="w-44"><Select value={spanType} onChange={(e) => setSpanType(e.target.value)} aria-label="Span type"><option value="">Any span type</option><option value="llm">Has LLM span</option><option value="tool">Has tool span</option><option value="http">Has HTTP span</option><option value="custom">Has custom span</option><option value="error">Has error span</option></Select></div>
        <div className="w-44"><Select value={hasError} onChange={(e) => setHasError(e.target.value)} aria-label="Error status"><option value="">Error: any</option><option value="true">With errors</option><option value="false">Without errors</option></Select></div>
      </div>
      {error && <p className="mb-4 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</p>}
      {!rows ? <Skeleton className="h-80" /> : rows.length === 0 ? (
        <EmptyState icon={ListOrdered} title="No executions match" description="Try clearing filters, or connect an agent and run it — executions will appear here." actionHref="/connect" actionLabel="Connect an agent" />
      ) : (
        <>
          <Card>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[920px] text-left text-sm">
                <thead><tr className="border-b border-zinc-100 text-xs text-zinc-500 dark:border-zinc-800">
                  <th className="px-5 py-3 font-medium">Agent</th><th className="px-3 py-3 font-medium">Input</th><th className="px-3 py-3 font-medium">Output</th>
                  <th className="px-3 py-3 font-medium">Status</th><th className="px-3 py-3 font-medium">Duration</th><th className="px-3 py-3 font-medium">Tokens</th>
                  <th className="px-3 py-3 font-medium">Model</th><th className="px-3 py-3 font-medium">Est. cost</th><th className="px-5 py-3 text-right font-medium">Timestamp</th>
                </tr></thead>
                <tbody>
                  {rows.map((e) => (
                    <tr key={e.id} className="border-b border-zinc-50 last:border-0 hover:bg-zinc-50 dark:border-zinc-800/60 dark:hover:bg-zinc-800/40">
                      <td className="px-5 py-3 font-medium"><Link href={`/executions/${e.id}`} className="hover:underline">{e.agent_name || "Unknown"}</Link><span className="block font-mono text-[10px] font-normal text-zinc-400">{e.id.slice(0, 8)}…</span>
                        {e.trace_id && <Link href={`/traces/${e.trace_id}`} className="block font-mono text-[10px] text-zinc-400 hover:underline">trace {e.trace_id.slice(0, 8)}…</Link>}</td>
                      <td className="max-w-[200px] px-3 py-3 text-zinc-600 dark:text-zinc-300">{truncate(e.input, 48)}</td>
                      <td className="max-w-[200px] px-3 py-3 text-zinc-600 dark:text-zinc-300">{e.status === "failed" ? <span className="text-red-600">{truncate(e.error, 48)}</span> : truncate(e.output, 48)}</td>
                      <td className="px-3 py-3"><StatusBadge status={e.status} /></td>
                      <td className="px-3 py-3 text-zinc-600 dark:text-zinc-300">{fmtDuration(e.duration_ms)}</td>
                      <td className="px-3 py-3 text-zinc-600 dark:text-zinc-300">{e.total_tokens == null ? "Unavailable" : e.total_tokens.toLocaleString()}</td>
                      <td className="px-3 py-3 text-zinc-600 dark:text-zinc-300">{e.model || "—"}</td>
                      <td className="px-3 py-3 text-zinc-600 dark:text-zinc-300">{fmtCost(e.estimated_cost)}</td>
                      <td className="px-5 py-3 text-right text-zinc-500">{fmtDate(e.started_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
          <div className="mt-4 flex items-center justify-between">
            <p className="text-sm text-zinc-500">{total} execution{total === 1 ? "" : "s"} · showing {offset + 1}–{Math.min(offset + LIMIT, total)}</p>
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
