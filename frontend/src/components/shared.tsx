"use client";
import * as React from "react";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { api, fmtCost, fmtDate, fmtDuration, statusTone, truncate, type Agent, type Execution, type Project } from "@/lib/api";
import { Badge } from "@/components/ui/field";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/field";

export function PageHeader({ title, description, action }: { title: string; description?: string; action?: React.ReactNode }) {
  return <div className="mb-6 flex flex-wrap items-start justify-between gap-4"><div><h1 className="text-xl font-semibold tracking-tight sm:text-2xl">{title}</h1>{description && <p className="mt-1 text-sm text-zinc-500 dark:text-zinc-400">{description}</p>}</div>{action}</div>;
}

export function EmptyState({ icon: Icon, title, description, actionHref, actionLabel }: { icon: React.ElementType; title: string; description: string; actionHref?: string; actionLabel?: string }) {
  return (
    <div className="flex flex-col items-center rounded-xl border border-dashed border-zinc-300 px-6 py-14 text-center dark:border-zinc-700">
      <div className="flex h-12 w-12 items-center justify-center rounded-full bg-zinc-100 dark:bg-zinc-800"><Icon className="h-6 w-6 text-zinc-500" /></div>
      <h3 className="mt-4 font-semibold">{title}</h3>
      <p className="mt-1 max-w-sm text-sm text-zinc-500 dark:text-zinc-400">{description}</p>
      {actionHref && <Link href={actionHref} className="mt-5"><Button>{actionLabel} <ArrowRight className="h-4 w-4" /></Button></Link>}
    </div>
  );
}

export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={statusTone(status)}>{status}</Badge>;
}

export function ExecutionTable({ rows, showAgent = true }: { rows: Execution[]; showAgent?: boolean }) {
  if (!rows.length) return <p className="px-5 py-8 text-center text-sm text-zinc-500">No executions recorded yet.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[720px] text-left text-sm">
        <thead><tr className="border-b border-zinc-100 text-xs text-zinc-500 dark:border-zinc-800">
          {showAgent && <th className="px-5 py-3 font-medium">Agent</th>}
          <th className="px-3 py-3 font-medium">Input</th><th className="px-3 py-3 font-medium">Status</th>
          <th className="px-3 py-3 font-medium">Duration</th><th className="px-3 py-3 font-medium">Tokens</th>
          <th className="px-3 py-3 font-medium">Est. cost</th><th className="px-5 py-3 text-right font-medium">Time</th>
        </tr></thead>
        <tbody>
          {rows.map((e) => (
            <tr key={e.id} className="border-b border-zinc-50 last:border-0 hover:bg-zinc-50 dark:border-zinc-800/60 dark:hover:bg-zinc-800/40">
              {showAgent && <td className="px-5 py-3 font-medium"><Link className="hover:underline" href={`/executions/${e.id}`}>{e.agent_name || "Unknown agent"}</Link></td>}
              <td className="max-w-[260px] px-3 py-3 text-zinc-600 dark:text-zinc-300">{!showAgent ? <Link className="hover:underline" href={`/executions/${e.id}`}>{truncate(e.input)}</Link> : truncate(e.input)}</td>
              <td className="px-3 py-3"><StatusBadge status={e.status} /></td>
              <td className="px-3 py-3 text-zinc-600 dark:text-zinc-300">{fmtDuration(e.duration_ms)}</td>
              <td className="px-3 py-3 text-zinc-600 dark:text-zinc-300">{e.total_tokens == null ? "Unavailable" : e.total_tokens.toLocaleString()}</td>
              <td className="px-3 py-3 text-zinc-600 dark:text-zinc-300">{fmtCost(e.estimated_cost)}</td>
              <td className="px-5 py-3 text-right text-zinc-500">{fmtDate(e.started_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function useProjects() {
  const [projects, setProjects] = React.useState<Project[]>([]);
  React.useEffect(() => { api<Project[]>("/api/v1/projects").then(setProjects).catch(() => {}); }, []);
  return projects;
}

export function ProjectSelect({ projects, value, onChange, allLabel = "All projects" }: { projects: Project[]; value: string; onChange: (v: string) => void; allLabel?: string }) {
  return (
    <div className="w-52">
      <Select value={value} onChange={(e) => onChange(e.target.value)} aria-label="Project">
        <option value="">{allLabel}</option>
        {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
      </Select>
    </div>
  );
}

export function useAgents(projectId?: string) {
  const [agents, setAgents] = React.useState<Agent[]>([]);
  React.useEffect(() => {
    const qs = projectId ? `?project_id=${projectId}` : "";
    api<Agent[]>(`/api/v1/agents${qs}`).then(setAgents).catch(() => {});
  }, [projectId]);
  return agents;
}
