"use client";
import * as React from "react";
import Link from "next/link";
import { RefreshCw, TriangleAlert, X } from "lucide-react";
import { api, fmtDate, type Agent, type AnomalyItem } from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Badge, Select, Skeleton } from "@/components/ui/field";
import { Button } from "@/components/ui/button";
import { EmptyState, PageHeader } from "@/components/shared";

const DETECTORS = ["failure_rate", "duration", "tokens", "cost", "volume_drop", "tool_failures", "repeated_errors", "model_shift"];
function sevTone(s: string): "red" | "amber" | "zinc" { return s === "high" ? "red" : s === "medium" ? "amber" : "zinc"; }
function fmtVal(v: unknown): string {
  if (v == null) return "—";
  if (typeof v === "number") return Math.abs(v) < 1 && v !== 0 ? v.toFixed(4) : v.toLocaleString(undefined, { maximumFractionDigits: 4 });
  return String(v);
}

export default function AnomaliesPage() {
  const [agents, setAgents] = React.useState<Agent[]>([]);
  const [items, setItems] = React.useState<AnomalyItem[] | null>(null);
  const [total, setTotal] = React.useState(0);
  const [agentId, setAgentId] = React.useState("");
  const [detector, setDetector] = React.useState("");
  const [severity, setSeverity] = React.useState("");
  const [status, setStatus] = React.useState("open");
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState("");

  React.useEffect(() => { api<Agent[]>("/api/v1/agents").then(setAgents).catch(() => {}); }, []);

  const load = React.useCallback(() => {
    const p = new URLSearchParams({ limit: "100", status });
    if (agentId) p.set("agent_id", agentId);
    if (detector) p.set("detector", detector);
    if (severity) p.set("severity", severity);
    api<{ items: AnomalyItem[]; total: number }>(`/api/v1/anomalies?${p}`).then((r) => { setItems(r.items); setTotal(r.total); }).catch((e) => setError(e.message));
  }, [agentId, detector, severity, status]);
  React.useEffect(load, [load]);

  const evaluate = async () => {
    setBusy("eval"); setError(null);
    try { await api("/api/v1/intelligence/evaluate", { method: "POST", body: JSON.stringify(agentId ? { agent_id: agentId } : {}) }); load(); }
    catch (e) { setError(e instanceof Error ? e.message : "Evaluation failed."); } finally { setBusy(""); }
  };
  const dismiss = async (a: AnomalyItem) => {
    setBusy(a.id);
    try { await api(`/api/v1/anomalies/${a.id}/dismiss`, { method: "POST" }); setItems((prev) => (prev || []).filter((i) => i.id !== a.id)); setTotal((t) => Math.max(0, t - 1)); }
    catch (e) { setError(e instanceof Error ? e.message : "Could not dismiss."); } finally { setBusy(""); }
  };

  return (
    <>
      <PageHeader title="Anomalies" description="Unusual behaviour detected by comparing the recent window against each agent's own historical baseline. Findings require enough samples in both windows — ordinary fluctuations on low-volume agents are not flagged."
        action={<Button onClick={evaluate} disabled={busy === "eval"}><RefreshCw className="h-4 w-4" /> {busy === "eval" ? "Evaluating…" : "Re-evaluate now"}</Button>} />
      <div className="mb-4 flex flex-wrap gap-2">
        <div className="w-52"><Select value={agentId} onChange={(e) => setAgentId(e.target.value)} aria-label="Agent">
          <option value="">All agents</option>{agents.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </Select></div>
        <div className="w-44"><Select value={detector} onChange={(e) => setDetector(e.target.value)} aria-label="Detector">
          <option value="">All detectors</option>{DETECTORS.map((d) => <option key={d} value={d}>{d.replaceAll("_", " ")}</option>)}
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
        <EmptyState icon={TriangleAlert} title="No anomalies" description="No behaviour deviated enough from baseline to flag. Detectors need at least 20 executions in both the recent and baseline windows; quiet agents simply produce no findings." />
      ) : (
        <div className="space-y-3">
          <p className="text-xs text-zinc-500">{total} anomal{total === 1 ? "y" : "ies"} · severity reflects measured impact (size of the deviation), not urgency guesses.</p>
          {items.map((a) => (
            <Card key={a.id}><CardContent className="py-4">
              <div className="flex flex-wrap items-start gap-2">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="font-medium">{a.title}</h3>
                    <Badge tone={sevTone(a.severity)}>{a.severity}</Badge>
                    <Badge tone="zinc">{a.detector.replaceAll("_", " ")}</Badge>
                    {a.status === "dismissed" && <Badge tone="zinc">dismissed</Badge>}
                  </div>
                  <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-300">{a.explanation}</p>
                  <p className="mt-1 text-xs text-zinc-500">
                    {a.agent_name && a.agent_id && <Link className="underline-offset-2 hover:underline" href={`/agents/${a.agent_id}`}>{a.agent_name}</Link>}
                    {" · "}detected {fmtDate(a.detected_at)} · window {fmtDate(a.window.start)} → {fmtDate(a.window.end)}
                    {" · "}baseline {fmtDate(a.window.baseline_start)} → {fmtDate(a.window.baseline_end)}
                  </p>
                  <details className="mt-2">
                    <summary className="cursor-pointer text-xs font-medium text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200">Measurements behind this finding</summary>
                    <dl className="mt-2 grid grid-cols-2 gap-x-6 gap-y-1 text-xs sm:grid-cols-3">
                      {Object.entries(a.metrics).map(([k, v]) => (
                        <div key={k} className="flex justify-between gap-2"><dt className="text-zinc-500">{k}</dt><dd className="font-medium">{fmtVal(v)}</dd></div>
                      ))}
                    </dl>
                  </details>
                </div>
                {a.status === "open" && <Button size="sm" variant="ghost" className="shrink-0" onClick={() => dismiss(a)} disabled={busy === a.id}><X className="h-3.5 w-3.5" /> Dismiss</Button>}
              </div>
            </CardContent></Card>
          ))}
        </div>
      )}
    </>
  );
}
