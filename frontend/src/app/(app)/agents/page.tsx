"use client";
import * as React from "react";
import Link from "next/link";
import { Bot, Plus, Search } from "lucide-react";
import { api, fmtCost, fmtDate, fmtDuration, agentTone, type Agent, type Project } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Badge, Input, Label, Select, Skeleton, Textarea } from "@/components/ui/field";
import { Button } from "@/components/ui/button";
import { EmptyState, PageHeader, ProjectSelect, useProjects } from "@/components/shared";

type SortKey = "recent" | "name" | "executions" | "success_rate";

export default function AgentsPage() {
  const projects = useProjects();
  const [projectId, setProjectId] = React.useState("");
  const [agents, setAgents] = React.useState<Agent[] | null>(null);
  const [showForm, setShowForm] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [query, setQuery] = React.useState("");
  const [statusFilter, setStatusFilter] = React.useState("");
  const [sort, setSort] = React.useState<SortKey>("recent");
  const [form, setForm] = React.useState({ name: "", description: "", framework: "custom", integration_type: "sdk", project_id: "", new_project: "" });
  const [busy, setBusy] = React.useState(false);

  const load = React.useCallback(() => {
    const qs = projectId ? `?project_id=${projectId}` : "";
    api<Agent[]>(`/api/v1/agents${qs}`).then(setAgents).catch((e) => setError(e.message));
  }, [projectId]);
  React.useEffect(load, [load]);
  React.useEffect(() => { if (projects[0] && !form.project_id) setForm((f) => ({ ...f, project_id: projects[0].id })); }, [projects, form.project_id]);

  const create = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setError(null);
    try {
      let pid = form.project_id;
      if (form.new_project.trim()) {
        const p = await api<Project>("/api/v1/projects", { method: "POST", body: JSON.stringify({ name: form.new_project.trim() }) });
        pid = p.id;
      }
      if (!pid) throw new Error("Select a project or create a new one.");
      await api("/api/v1/agents", { method: "POST", body: JSON.stringify({ project_id: pid, name: form.name, description: form.description, framework: form.framework, integration_type: form.integration_type }) });
      setForm({ name: "", description: "", framework: "custom", integration_type: "sdk", project_id: pid, new_project: "" }); setShowForm(false); load();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not create agent."); } finally { setBusy(false); }
  };

  const visible = React.useMemo(() => {
    if (!agents) return null;
    let rows = agents.filter((a) =>
      (!query || a.name.toLowerCase().includes(query.toLowerCase()) || (a.description || "").toLowerCase().includes(query.toLowerCase())) &&
      (!statusFilter || a.status === statusFilter));
    rows = [...rows].sort((x, y) => {
      if (sort === "name") return x.name.localeCompare(y.name);
      if (sort === "executions") return y.execution_count - x.execution_count;
      if (sort === "success_rate") return (y.success_rate ?? -1) - (x.success_rate ?? -1);
      return new Date(y.last_seen_at || y.created_at).getTime() - new Date(x.last_seen_at || x.created_at).getTime();
    });
    return rows;
  }, [agents, query, statusFilter, sort]);

  return (
    <>
      <PageHeader title="Agents" description="Agents you monitor with AgentOps. Status is derived from recent telemetry — never from registration alone."
        action={<div className="flex flex-wrap gap-2"><ProjectSelect projects={projects} value={projectId} onChange={setProjectId} /><Button onClick={() => setShowForm((s) => !s)}><Plus className="h-4 w-4" /> Register agent</Button></div>} />

      {showForm && (
        <Card className="mb-6"><form onSubmit={create} className="space-y-4 px-5 py-5">
          <h3 className="font-semibold">Register a new agent</h3>
          {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</p>}
          <div className="grid gap-4 sm:grid-cols-2">
            <div><Label>Project</Label><Select value={form.project_id} onChange={(e) => setForm({ ...form, project_id: e.target.value })} disabled={!!form.new_project}><option value="">Select a project…</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></div>
            <div><Label>Or create a new project</Label><Input value={form.new_project} onChange={(e) => setForm({ ...form, new_project: e.target.value })} placeholder="New project name (optional)" /></div>
            <div><Label>Agent name *</Label><Input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Customer Support Agent" /></div>
            <div><Label>Framework / integration</Label><Input value={form.framework} onChange={(e) => setForm({ ...form, framework: e.target.value })} placeholder="custom, langchain, langgraph…" /></div>
            <div><Label>Integration type</Label><Select value={form.integration_type} onChange={(e) => setForm({ ...form, integration_type: e.target.value })}><option value="sdk">Python SDK</option><option value="http">HTTP API</option><option value="custom">Custom</option></Select></div>
          </div>
          <div><Label>Description</Label><Textarea rows={2} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="What does this agent do?" /></div>
          <div className="flex gap-2"><Button type="submit" disabled={busy}>{busy ? "Registering…" : "Register agent"}</Button><Button type="button" variant="outline" onClick={() => setShowForm(false)}>Cancel</Button></div>
          <p className="text-xs text-zinc-500">Next: generate an ingestion API key in <Link href="/connect" className="underline underline-offset-2">Connect Agent</Link> and wire up the SDK.</p>
        </form></Card>
      )}

      <div className="mb-4 flex flex-wrap gap-2">
        <div className="relative w-64"><Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-400" /><Input className="pl-9" placeholder="Search agents…" value={query} onChange={(e) => setQuery(e.target.value)} /></div>
        <div className="w-44"><Select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}><option value="">Any status</option><option value="active">Active</option><option value="idle">Idle</option><option value="inactive">Inactive</option></Select></div>
        <div className="w-52"><Select value={sort} onChange={(e) => setSort(e.target.value as SortKey)} aria-label="Sort"><option value="recent">Sort: latest activity</option><option value="name">Sort: name</option><option value="executions">Sort: executions</option><option value="success_rate">Sort: success rate</option></Select></div>
      </div>

      {!visible ? <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-48" />)}</div>
        : agents && agents.length === 0 ? <EmptyState icon={Bot} title="No agents yet" description="Register your first externally-built agent, then connect it with the SDK or HTTP API." actionHref="/connect" actionLabel="Connect your first agent" />
        : visible.length === 0 ? <EmptyState icon={Bot} title="No agents match your filters" description="Try a different search term or status filter." />
        : <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {visible.map((a) => (
              <Link key={a.id} href={`/agents/${a.id}`} className="block">
                <Card className="h-full transition hover:border-zinc-300 dark:hover:border-zinc-700"><div className="px-5 py-5">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-zinc-100 dark:bg-zinc-800"><Bot className="h-5 w-5" /></div>
                    <Badge tone={agentTone(a.status)}>{a.status}</Badge>
                  </div>
                  <h3 className="mt-3 font-semibold">{a.name}</h3>
                  <p className="mt-1 line-clamp-2 min-h-10 text-sm text-zinc-500">{a.description || "No description yet."}</p>
                  <dl className="mt-4 space-y-1.5 text-xs text-zinc-500">
                    <div className="flex justify-between"><dt>Framework</dt><dd className="font-medium text-zinc-700 dark:text-zinc-200">{a.framework} · {a.integration_type || "custom"}</dd></div>
                    <div className="flex justify-between"><dt>Executions</dt><dd className="font-medium text-zinc-700 dark:text-zinc-200">{a.execution_count} ({a.successful_executions ?? 0} ✓ / {a.failed_executions ?? 0} ✗)</dd></div>
                    <div className="flex justify-between"><dt>Success rate</dt><dd className="font-medium text-zinc-700 dark:text-zinc-200">{a.success_rate == null ? "—" : `${a.success_rate}%`}</dd></div>
                    <div className="flex justify-between"><dt>Avg duration</dt><dd className="font-medium text-zinc-700 dark:text-zinc-200">{fmtDuration(a.avg_duration_ms)}</dd></div>
                    <div className="flex justify-between"><dt>Tokens / est. cost</dt><dd className="font-medium text-zinc-700 dark:text-zinc-200">{a.total_tokens == null ? "Unavailable" : a.total_tokens.toLocaleString()} · {fmtCost(a.estimated_cost)}</dd></div>
                    <div className="flex justify-between"><dt>Latest activity</dt><dd className="font-medium text-zinc-700 dark:text-zinc-200">{fmtDate(a.last_seen_at)}</dd></div>
                  </dl>
                </div></Card>
              </Link>
            ))}
          </div>}
    </>
  );
}
