"use client";
import * as React from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, Bot, CheckCircle2, CircleAlert, Clock3, Coins, Cpu, Gauge, Wrench, Zap, Flag, Play } from "lucide-react";
import { api, fmtCost, fmtDate, fmtDuration, type Execution } from "@/lib/api";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Badge, Skeleton } from "@/components/ui/field";
import { PageHeader, StatusBadge } from "@/components/shared";

function eventIcon(type: string) {
  switch (type) {
    case "started": return Play;
    case "llm_call": return Cpu;
    case "tool_invocation": case "tool_response": return Wrench;
    case "final_response": return Zap;
    case "completed": return CheckCircle2;
    case "failed": case "error": return CircleAlert;
    default: return Clock3;
  }
}
function pretty(v?: string | null) {
  if (!v) return null;
  try { return JSON.stringify(JSON.parse(v), null, 2); } catch { return v; }
}

export default function ExecutionDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [ex, setEx] = React.useState<Execution | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  React.useEffect(() => { api<Execution>(`/api/v1/executions/${id}`).then(setEx).catch((e) => setError(e.message)); }, [id]);
  if (error) return <p className="rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</p>;
  if (!ex) return <Skeleton className="h-96" />;

  const start = new Date(ex.started_at).getTime();
  const sorted = [...(ex.events || [])].sort((a, b) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime());

  return (
    <>
      <Link href="/executions" className="mb-4 inline-flex items-center gap-1 text-sm text-zinc-500 hover:text-zinc-900 dark:hover:text-white"><ArrowLeft className="h-4 w-4" /> All executions</Link>
      <PageHeader title={ex.agent_name || "Execution"} description={`Execution ${ex.id}`}
        action={<div className="flex gap-2"><StatusBadge status={ex.status} />{ex.source === "dashboard_test" && <Badge tone="amber">dashboard test</Badge>}</div>} />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[
          { icon: Clock3, l: "Duration", v: fmtDuration(ex.duration_ms) },
          { icon: Cpu, l: "Model", v: ex.model || "Unavailable" },
          { icon: Gauge, l: "Tokens", v: ex.total_tokens == null ? "Unavailable" : `${ex.total_tokens.toLocaleString()} (prompt ${ex.prompt_tokens ?? "—"} · completion ${ex.completion_tokens ?? "—"})` },
          { icon: Coins, l: "Estimated cost", v: fmtCost(ex.estimated_cost) },
        ].map((m) => (
          <Card key={m.l}><CardContent className="py-5"><p className="flex items-center gap-1.5 text-xs text-zinc-500"><m.icon className="h-3.5 w-3.5" />{m.l}</p><p className="mt-1.5 break-words font-semibold">{m.v}</p></CardContent></Card>
        ))}
      </div>
      <p className="mt-2 text-xs text-zinc-500">Costs are estimates from configurable list pricing. “Unavailable” means the provider didn’t report usage or pricing isn’t configured for that model — values are never invented.</p>

      <div className="mt-4 grid gap-4 lg:grid-cols-5">
        <div className="space-y-4 lg:col-span-3">
          <Card><CardHeader title="Input" /><CardContent><pre className="whitespace-pre-wrap break-words rounded-lg bg-zinc-50 p-3 text-sm dark:bg-zinc-800/60">{pretty(ex.input) || "—"}</pre></CardContent></Card>
          <Card><CardHeader title="Final output" /><CardContent><pre className="whitespace-pre-wrap break-words rounded-lg bg-zinc-50 p-3 text-sm dark:bg-zinc-800/60">{pretty(ex.output) || "—"}</pre></CardContent></Card>
          {ex.error && <Card className="border-red-200 dark:border-red-900"><CardHeader title="Error" /><CardContent><pre className="whitespace-pre-wrap break-words rounded-lg bg-red-50 p-3 text-sm text-red-800 dark:bg-red-950/50 dark:text-red-200">{ex.error}</pre></CardContent></Card>}

          <Card><CardHeader title="Timeline" description="Only steps your agent actually recorded are shown." /><CardContent>
            {sorted.length === 0 ? <p className="text-sm text-zinc-500">No events were recorded for this execution. Use the SDK’s <code>record_llm_call</code> / <code>record_tool_call</code> (or the HTTP events endpoint) to populate the timeline.</p> : (
              <ol className="relative space-y-5 border-l border-zinc-200 pl-8 dark:border-zinc-800">
                {sorted.map((ev) => {
                  const Icon = eventIcon(ev.event_type);
                  const offset = Math.max(0, new Date(ev.timestamp).getTime() - start);
                  return (
                    <li key={ev.id} className="relative">
                      <span className="absolute -left-[43px] flex h-7 w-7 items-center justify-center rounded-full border border-zinc-200 bg-white dark:border-zinc-700 dark:bg-zinc-900"><Icon className={`h-3.5 w-3.5 ${ev.event_type === "failed" || ev.event_type === "error" ? "text-red-600" : ev.event_type === "completed" ? "text-emerald-600" : "text-zinc-500"}`} /></span>
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="text-sm font-medium">{ev.name || ev.event_type}</p>
                        <Badge tone="zinc">{ev.event_type}</Badge>
                        {ev.duration_ms != null && <span className="text-xs text-zinc-500">{fmtDuration(ev.duration_ms)}</span>}
                        <span className="text-xs text-zinc-400">+{fmtDuration(offset)} · {fmtDate(ev.timestamp)}</span>
                      </div>
                      {ev.input && <pre className="mt-1.5 whitespace-pre-wrap break-words rounded-lg bg-zinc-50 p-2.5 text-xs dark:bg-zinc-800/60">{pretty(ev.input)}</pre>}
                      {ev.output && <pre className="mt-1.5 whitespace-pre-wrap break-words rounded-lg bg-zinc-50 p-2.5 text-xs dark:bg-zinc-800/60">{pretty(ev.output)}</pre>}
                      {ev.status === "failed" && <Badge tone="red">failed</Badge>}
                    </li>
                  );
                })}
              </ol>
            )}
          </CardContent></Card>
        </div>

        <div className="space-y-4 lg:col-span-2">
          <Card><CardHeader title="Overview" /><CardContent className="space-y-3 text-sm">
            <Row k="Agent" v={ex.agent_name || "—"} />
            <Row k="Status" v={ex.status} />
            <Row k="Started" v={fmtDate(ex.started_at)} />
            <Row k="Completed" v={fmtDate(ex.completed_at)} />
            <Row k="Duration" v={fmtDuration(ex.duration_ms)} />
            <Row k="Model" v={ex.model || "Unavailable"} />
            <Row k="Prompt tokens" v={ex.prompt_tokens == null ? "Unavailable" : String(ex.prompt_tokens)} />
            <Row k="Completion tokens" v={ex.completion_tokens == null ? "Unavailable" : String(ex.completion_tokens)} />
            <Row k="Estimated cost" v={fmtCost(ex.estimated_cost)} />
            <Row k="Source" v={ex.source || "sdk"} />
            {ex.trace_id && <div className="pt-2"><Link href={`/traces/${ex.trace_id}`} className="inline-flex items-center gap-1.5 text-sm font-medium underline-offset-2 hover:underline"><Flag className="h-4 w-4" /> Open in trace explorer (waterfall)</Link><p className="mt-1 font-mono text-[10px] text-zinc-400">trace {ex.trace_id}</p></div>}
            {ex.agent && <div className="pt-2"><Link href={`/agents/${ex.agent.id}`} className="inline-flex items-center gap-1.5 text-sm font-medium underline-offset-2 hover:underline"><Bot className="h-4 w-4" /> View agent analytics</Link></div>}
          </CardContent></Card>
          {ex.metadata && <Card><CardHeader title="Metadata" /><CardContent><pre className="overflow-x-auto rounded-lg bg-zinc-50 p-3 text-xs dark:bg-zinc-800/60">{JSON.stringify(ex.metadata, null, 2)}</pre></CardContent></Card>}
          <Card><CardHeader title="About this trace" /><CardContent><p className="flex gap-2 text-sm leading-relaxed text-zinc-500"><Flag className="mt-0.5 h-4 w-4 shrink-0" /> This trace contains exactly what your agent sent via the SDK or HTTP API. Missing steps or token counts mean they weren’t reported — AgentOps does not fabricate them.</p></CardContent></Card>
        </div>
      </div>
    </>
  );
}
function Row({ k, v }: { k: string; v: string }) {
  return <div className="flex items-start justify-between gap-4"><span className="text-zinc-500">{k}</span><span className="text-right font-medium">{v}</span></div>;
}
