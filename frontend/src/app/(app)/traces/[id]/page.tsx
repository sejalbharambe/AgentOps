"use client";
import * as React from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, ChevronDown, ChevronRight, CircleAlert, Coins, Cpu, ExternalLink, Flag, Gauge, Wrench, Zap } from "lucide-react";
import { api, fmtCost, fmtDate, fmtDuration, type Span, type Trace } from "@/lib/api";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Badge, Skeleton } from "@/components/ui/field";
import { PageHeader, StatusBadge } from "@/components/shared";

function typeIcon(type: string) {
  if (type === "llm") return Cpu;
  if (type === "tool") return Wrench;
  if (type === "http") return ExternalLink;
  if (type === "error") return CircleAlert;
  return Zap;
}
function typeTone(type: string): "blue" | "amber" | "zinc" | "red" {
  if (type === "llm") return "blue";
  if (type === "tool") return "amber";
  if (type === "error") return "red";
  return "zinc";
}
function typeBar(type: string, failed: boolean) {
  if (failed) return "bg-red-500";
  if (type === "llm") return "bg-sky-500";
  if (type === "tool") return "bg-amber-500";
  if (type === "http") return "bg-violet-500";
  return "bg-zinc-400";
}
function pretty(v?: string | null) {
  if (!v) return null;
  try { return JSON.stringify(JSON.parse(v), null, 2); } catch { return v; }
}

export default function TraceDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [trace, setTrace] = React.useState<Trace | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [collapsed, setCollapsed] = React.useState<Set<string>>(new Set());
  const [selectedId, setSelectedId] = React.useState<string | null>(null);

  React.useEffect(() => { api<Trace>(`/api/v1/traces/${id}`).then(setTrace).catch((e) => setError(e.message)); }, [id]);
  if (error) return <p className="rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</p>;
  if (!trace) return <Skeleton className="h-96" />;

  const spans = trace.spans || [];
  const byId = new Map(spans.map((s) => [s.id, s]));
  const byClient = new Map(spans.filter((s) => s.client_span_id).map((s) => [s.client_span_id as string, s]));
  const parentOf = (s: Span): Span | undefined => byId.get(s.parent_span_id || "") || (s.parent_client_span_id ? byClient.get(s.parent_client_span_id) : undefined);
  const childrenOf = new Map<string, Span[]>();
  const roots: Span[] = [];
  for (const s of spans) {
    const p = parentOf(s);
    if (p && p.id !== s.id) { if (!childrenOf.has(p.id)) childrenOf.set(p.id, []); childrenOf.get(p.id)!.push(s); }
    else roots.push(s);
  }
  const visible: Span[] = [];
  const walk = (s: Span) => { visible.push(s); if (!collapsed.has(s.id)) for (const c of childrenOf.get(s.id) || []) walk(c); };
  roots.forEach(walk);

  const startMs = new Date(trace.started_at).getTime();
  const endMs = trace.completed_at ? new Date(trace.completed_at).getTime() : Math.max(startMs, ...spans.map((s) => new Date(s.started_at).getTime() + (s.duration_ms || 0)), startMs);
  const totalMs = Math.max(1, endMs - startMs);
  const slowest = spans.reduce<Span | null>((best, s) => (!best || (s.duration_ms || 0) > (best.duration_ms || 0) ? s : best), null);
  const selected = spans.find((s) => s.id === selectedId) || null;

  const toggle = (sid: string) => setCollapsed((prev) => { const n = new Set(prev); n.has(sid) ? n.delete(sid) : n.add(sid); return n; });

  return (
    <>
      <Link href="/traces" className="mb-4 inline-flex items-center gap-1 text-sm text-zinc-500 hover:text-zinc-900 dark:hover:text-white"><ArrowLeft className="h-4 w-4" /> All traces</Link>
      <PageHeader title={trace.name} description={`${trace.agent_name || "Agent"} · trace ${trace.id}`}
        action={<div className="flex gap-2"><StatusBadge status={trace.status} />{trace.execution_id && <Link href={`/executions/${trace.execution_id}`} className="text-sm font-medium underline-offset-2 hover:underline self-center">Classic timeline</Link>}</div>} />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        {[
          { icon: Gauge, l: "Duration", v: fmtDuration(trace.duration_ms) },
          { icon: Zap, l: "Spans", v: String(trace.span_count ?? spans.length) },
          { icon: Cpu, l: "LLM / tool spans", v: `${trace.llm_spans ?? 0} / ${trace.tool_spans ?? 0}` },
          { icon: Coins, l: "Tokens", v: trace.total_tokens == null ? "Unavailable" : trace.total_tokens.toLocaleString() },
          { icon: Flag, l: "Est. span cost", v: fmtCost(trace.estimated_cost) },
        ].map((m) => (
          <Card key={m.l}><CardContent className="py-4"><p className="flex items-center gap-1.5 text-xs text-zinc-500"><m.icon className="h-3.5 w-3.5" />{m.l}</p><p className="mt-1 font-semibold">{m.v}</p></CardContent></Card>
        ))}
      </div>
      <p className="mt-2 text-xs text-zinc-500">Started {fmtDate(trace.started_at)}{trace.completed_at ? ` · completed ${fmtDate(trace.completed_at)}` : " · still running"}. Only operations your agent actually recorded are shown.</p>

      <div className="mt-4 grid gap-4 lg:grid-cols-5">
        <Card className="lg:col-span-3"><CardHeader title="Waterfall" description="Select a span to inspect it. Indentation shows nesting." /><CardContent>
          {visible.length === 0 ? <p className="py-8 text-center text-sm text-zinc-500">No spans recorded for this trace yet — spans appear when the agent uses <code>trace.span(...)</code>, <code>record_llm_call</code> or <code>record_tool_call</code>.</p> : (
            <div className="space-y-1">
              {visible.map((s) => {
                const Icon = typeIcon(s.span_type);
                const off = Math.max(0, new Date(s.started_at).getTime() - startMs);
                const left = Math.min(98, (off / totalMs) * 100);
                const width = Math.max(1.2, ((s.duration_ms || 0) / totalMs) * 100);
                const hasChildren = (childrenOf.get(s.id) || []).length > 0;
                const isSel = selectedId === s.id;
                return (
                  <div key={s.id}>
                    <button onClick={() => setSelectedId(s.id)} className={`flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm ${isSel ? "bg-zinc-100 dark:bg-zinc-800" : "hover:bg-zinc-50 dark:hover:bg-zinc-800/50"}`}>
                      <span style={{ width: (s.depth || 0) * 18 }} className="shrink-0" />
                      {hasChildren
                        ? <span role="button" aria-label="Toggle" onClick={(e) => { e.stopPropagation(); toggle(s.id); }} className="shrink-0 text-zinc-400">{collapsed.has(s.id) ? <ChevronRight className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}</span>
                        : <span className="w-4 shrink-0" />}
                      <Icon className={`h-4 w-4 shrink-0 ${s.status === "failed" ? "text-red-600" : "text-zinc-500"}`} />
                      <span className="min-w-0 flex-1 truncate font-medium">{s.name}</span>
                      {slowest && slowest.id === s.id && spans.length > 1 && <Badge tone="amber">slowest</Badge>}
                      <Badge tone={typeTone(s.span_type)}>{s.span_type}</Badge>
                      <span className="hidden w-40 shrink-0 sm:block"><span className="relative block h-2 rounded-full bg-zinc-100 dark:bg-zinc-800"><span className={`absolute h-2 rounded-full ${typeBar(s.span_type, s.status === "failed")}`} style={{ left: `${left}%`, width: `${Math.min(width, 100 - left)}%` }} /></span></span>
                      <span className="w-16 shrink-0 text-right text-xs text-zinc-500">{fmtDuration(s.duration_ms)}</span>
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent></Card>

        <div className="lg:col-span-2">
          {selected ? (
            <Card><CardHeader title={selected.name} description={`${selected.span_type} span · ${selected.status}`} action={<Badge tone={typeTone(selected.span_type)}>{selected.span_type}</Badge>} /><CardContent className="space-y-4">
              <div className="grid grid-cols-2 gap-3 text-sm">
                <div><p className="text-xs text-zinc-500">Duration</p><p className="font-medium">{fmtDuration(selected.duration_ms)}</p></div>
                <div><p className="text-xs text-zinc-500">Started</p><p className="font-medium">{fmtDate(selected.started_at)}</p></div>
                <div><p className="text-xs text-zinc-500">Model</p><p className="font-medium">{selected.model || "—"}</p></div>
                <div><p className="text-xs text-zinc-500">Tokens</p><p className="font-medium">{selected.total_tokens == null ? "Unavailable" : selected.total_tokens.toLocaleString()}</p></div>
                <div><p className="text-xs text-zinc-500">Est. cost</p><p className="font-medium">{fmtCost(selected.estimated_cost)}</p></div>
                <div><p className="text-xs text-zinc-500">Status</p><p className="font-medium">{selected.status}</p></div>
              </div>
              {selected.error_message && <div><p className="mb-1 text-xs font-medium text-red-600">Error</p><pre className="whitespace-pre-wrap break-words rounded-lg bg-red-50 p-3 text-xs text-red-800 dark:bg-red-950/50 dark:text-red-200">{selected.error_message}</pre></div>}
              {selected.input && <div><p className="mb-1 text-xs font-medium text-zinc-500">Input</p><pre className="whitespace-pre-wrap break-words rounded-lg bg-zinc-50 p-3 text-xs dark:bg-zinc-800/60">{pretty(selected.input)}</pre></div>}
              {selected.output && <div><p className="mb-1 text-xs font-medium text-zinc-500">Output</p><pre className="whitespace-pre-wrap break-words rounded-lg bg-zinc-50 p-3 text-xs dark:bg-zinc-800/60">{pretty(selected.output)}</pre></div>}
              {selected.metadata && <div><p className="mb-1 text-xs font-medium text-zinc-500">Metadata</p><pre className="overflow-x-auto rounded-lg bg-zinc-50 p-3 text-xs dark:bg-zinc-800/60">{JSON.stringify(selected.metadata, null, 2)}</pre></div>}
            </CardContent></Card>
          ) : (
            <Card><CardContent className="py-10 text-center text-sm text-zinc-500">Select a span in the waterfall to inspect its input, output, model, tokens and cost.</CardContent></Card>
          )}
          {trace.execution && (
            <Card className="mt-4"><CardHeader title="Execution summary" /><CardContent className="space-y-2 text-sm">
              <p><span className="text-zinc-500">Input: </span>{truncate(trace.execution.input)}</p>
              <p><span className="text-zinc-500">Output: </span>{truncate(trace.execution.output)}</p>
              {trace.execution.error && <p className="text-red-600">{trace.execution.error}</p>}
            </CardContent></Card>
          )}
        </div>
      </div>
    </>
  );
}
function truncate(s?: string | null, n = 140) { return !s ? "—" : s.length > n ? s.slice(0, n) + "…" : s; }
