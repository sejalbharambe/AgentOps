"use client";
import * as React from "react";
import Link from "next/link";
import { Lightbulb, RefreshCw, Sparkles, X } from "lucide-react";
import { api, fmtDate, type Agent, type InsightItem } from "@/lib/api";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Badge, Select, Skeleton } from "@/components/ui/field";
import { Button } from "@/components/ui/button";
import { EmptyState, PageHeader } from "@/components/shared";

const CATEGORIES = ["failures", "latency", "cost", "tokens", "tools", "models", "volume"];
function sevTone(s: string): "red" | "amber" | "zinc" | "blue" { return s === "high" ? "red" : s === "medium" ? "amber" : "zinc"; }
function fmtVal(v: unknown): string {
  if (v == null) return "—";
  if (typeof v === "number") return Math.abs(v) < 1 && v !== 0 ? v.toFixed(4) : v.toLocaleString(undefined, { maximumFractionDigits: 4 });
  return String(v);
}

export default function InsightsPage() {
  const [agents, setAgents] = React.useState<Agent[]>([]);
  const [items, setItems] = React.useState<InsightItem[] | null>(null);
  const [total, setTotal] = React.useState(0);
  const [agentId, setAgentId] = React.useState("");
  const [category, setCategory] = React.useState("");
  const [severity, setSeverity] = React.useState("");
  const [status, setStatus] = React.useState("open");
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState("");
  const [aiText, setAiText] = React.useState<Record<string, string>>({});
  const [aiNote, setAiNote] = React.useState<Record<string, string>>({});

  React.useEffect(() => { api<Agent[]>("/api/v1/agents").then(setAgents).catch(() => {}); }, []);

  const load = React.useCallback(() => {
    const p = new URLSearchParams({ limit: "100", status });
    if (agentId) p.set("agent_id", agentId);
    if (category) p.set("category", category);
    if (severity) p.set("severity", severity);
    api<{ items: InsightItem[]; total: number }>(`/api/v1/insights?${p}`).then((r) => { setItems(r.items); setTotal(r.total); }).catch((e) => setError(e.message));
  }, [agentId, category, severity, status]);
  React.useEffect(load, [load]);

  const evaluate = async () => {
    setBusy("eval"); setError(null);
    try { await api("/api/v1/intelligence/evaluate", { method: "POST", body: JSON.stringify(agentId ? { agent_id: agentId } : {}) }); load(); }
    catch (e) { setError(e instanceof Error ? e.message : "Evaluation failed."); } finally { setBusy(""); }
  };
  const dismiss = async (ins: InsightItem) => {
    setBusy(ins.id);
    try { await api(`/api/v1/insights/${ins.id}/dismiss`, { method: "POST" }); setItems((prev) => (prev || []).filter((i) => i.id !== ins.id)); setTotal((t) => Math.max(0, t - 1)); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not dismiss."); } finally { setBusy(""); }
  };
  const explain = async (ins: InsightItem) => {
    setBusy(ins.id); setAiNote((n) => ({ ...n, [ins.id]: "" }));
    try {
      const r = await api<{ explanation: string }>(`/api/v1/insights/${ins.id}/explain`, { method: "POST" });
      setAiText((t) => ({ ...t, [ins.id]: r.explanation }));
    } catch (e) {
      const msg = e instanceof Error ? e.message : "AI explanation unavailable.";
      setAiNote((n) => ({ ...n, [ins.id]: /not configured/i.test(msg) ? "AI explanations are not configured on this instance — the deterministic insight above stands on its measured evidence." : `AI provider unavailable (${msg}). The deterministic insight is unaffected.` }));
    } finally { setBusy(""); }
  };

  return (
    <>
      <PageHeader title="Insights" description="Deterministic findings generated from your stored telemetry. Measured facts and pricing-based estimates are labelled — open the evidence on any insight to inspect the numbers behind it."
        action={<Button onClick={evaluate} disabled={busy === "eval"}><RefreshCw className="h-4 w-4" /> {busy === "eval" ? "Evaluating…" : "Re-evaluate now"}</Button>} />
      <div className="mb-4 flex flex-wrap gap-2">
        <div className="w-52"><Select value={agentId} onChange={(e) => setAgentId(e.target.value)} aria-label="Agent">
          <option value="">All agents</option>{agents.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </Select></div>
        <div className="w-40"><Select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
          <option value="">All categories</option>{CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
        </Select></div>
        <div className="w-36"><Select value={severity} onChange={(e) => setSeverity(e.target.value)} aria-label="Severity">
          <option value="">All severities</option><option value="high">high</option><option value="medium">medium</option><option value="low">low</option>
        </Select></div>
        <div className="w-36"><Select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
          <option value="open">Open</option><option value="all">All</option><option value="dismissed">Dismissed</option>
        </Select></div>
      </div>
      {error && <p className="mb-4 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</p>}
      {!items ? <Skeleton className="h-80" /> : items.length === 0 ? (
        <EmptyState icon={Lightbulb} title="No insights yet" description="Insights appear after the engine evaluates agents with enough telemetry (at least 20 executions in the recent window and 20 in the baseline). Ingest some agent traffic, then press “Re-evaluate now”." />
      ) : (
        <div className="space-y-3">
          <p className="text-xs text-zinc-500">{total} insight{total === 1 ? "" : "s"} · generated on read from stored telemetry; dismissed insights stay dismissed for their window.</p>
          {items.map((ins) => (
            <Card key={ins.id}><CardContent className="py-4">
              <div className="flex flex-wrap items-start gap-2">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="font-medium">{ins.title}</h3>
                    <Badge tone={sevTone(ins.severity)}>{ins.severity}</Badge>
                    <Badge tone={ins.kind === "estimate" ? "blue" : "green"}>{ins.kind === "estimate" ? "estimate (list pricing)" : "measured"}</Badge>
                    <Badge tone="zinc">{ins.category}</Badge>
                    {ins.status === "dismissed" && <Badge tone="zinc">dismissed</Badge>}
                  </div>
                  <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-300">{ins.summary}</p>
                  <p className="mt-1 text-xs text-zinc-500">
                    {ins.agent_name && <Link className="underline-offset-2 hover:underline" href={`/agents/${ins.agent_id}`}>{ins.agent_name}</Link>}
                    {" · "}generated {fmtDate(ins.generated_at)}
                  </p>
                  {ins.recommendation && <p className="mt-2 rounded-lg bg-zinc-50 px-3 py-2 text-sm dark:bg-zinc-900"><span className="font-medium">Suggested check:</span> {ins.recommendation}</p>}
                  <details className="mt-2">
                    <summary className="cursor-pointer text-xs font-medium text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200">Evidence (measured numbers)</summary>
                    <dl className="mt-2 grid grid-cols-2 gap-x-6 gap-y-1 text-xs sm:grid-cols-3">
                      {Object.entries(ins.evidence).map(([k, v]) => (
                        <div key={k} className="flex justify-between gap-2"><dt className="text-zinc-500">{k}</dt><dd className="font-medium">{fmtVal(v)}</dd></div>
                      ))}
                    </dl>
                  </details>
                  {aiText[ins.id] && (
                    <div className="mt-3 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-sm dark:border-blue-900 dark:bg-blue-950/40">
                      <p className="flex items-center gap-1.5 font-medium text-blue-800 dark:text-blue-200"><Sparkles className="h-3.5 w-3.5" /> AI explanation</p>
                      <p className="mt-1 text-blue-900 dark:text-blue-100">{aiText[ins.id]}</p>
                      <p className="mt-1 text-xs text-blue-700 dark:text-blue-300">Generated by the configured AI provider from the evidence numbers above — verify against them; it is not a verified fact.</p>
                    </div>
                  )}
                  {aiNote[ins.id] && <p className="mt-2 text-xs text-zinc-500">{aiNote[ins.id]}</p>}
                </div>
                {ins.status === "open" && (
                  <div className="flex shrink-0 flex-col gap-1.5">
                    <Button size="sm" variant="outline" onClick={() => explain(ins)} disabled={busy === ins.id}><Sparkles className="h-3.5 w-3.5" /> Explain with AI</Button>
                    <Button size="sm" variant="ghost" onClick={() => dismiss(ins)} disabled={busy === ins.id}><X className="h-3.5 w-3.5" /> Dismiss</Button>
                  </div>
                )}
              </div>
            </CardContent></Card>
          ))}
        </div>
      )}
    </>
  );
}
