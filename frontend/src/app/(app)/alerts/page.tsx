"use client";
import * as React from "react";
import Link from "next/link";
import { Bell, BellRing, Check, Plus, Trash2 } from "lucide-react";
import { api, fmtDate, type Agent, type AlertItem, type AlertRule, type Project } from "@/lib/api";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Badge, Input, Label, Select, Skeleton } from "@/components/ui/field";
import { Button } from "@/components/ui/button";
import { EmptyState, PageHeader, ProjectSelect, useAgents, useProjects } from "@/components/shared";

const CONDITIONS: Record<string, { label: string; thresholdLabel?: string; unit?: string }> = {
  execution_failure: { label: "Execution failure" },
  consecutive_failures: { label: "Consecutive failures" },
  duration_above: { label: "Duration above", thresholdLabel: "Threshold", unit: "seconds" },
  cost_above: { label: "Estimated cost above", thresholdLabel: "Threshold", unit: "USD per execution" },
  tokens_above: { label: "Token usage above", thresholdLabel: "Threshold", unit: "tokens per execution" },
  agent_inactivity: { label: "Agent inactivity", thresholdLabel: "Threshold", unit: "hours without telemetry" },
};
function sevTone(s: string): "red" | "amber" | "blue" | "zinc" { return s === "critical" ? "red" : s === "warning" ? "amber" : s === "info" ? "blue" : "zinc"; }

export default function AlertsPage() {
  const projects = useProjects();
  const [projectId, setProjectId] = React.useState("");
  const agents = useAgents(projectId || undefined);
  const [alerts, setAlerts] = React.useState<AlertItem[] | null>(null);
  const [rules, setRules] = React.useState<AlertRule[]>([]);
  const [severity, setSeverity] = React.useState("");
  const [unreadOnly, setUnreadOnly] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [msg, setMsg] = React.useState<string | null>(null);
  const [prefs, setPrefs] = React.useState({ email_enabled: false, email_address: "" });
  const [form, setForm] = React.useState({ name: "", condition_type: "execution_failure", threshold_value: "", threshold_count: "3", agent_id: "", severity: "warning", cooldown_minutes: "60", email_enabled: false });
  const [busy, setBusy] = React.useState(false);

  const loadAlerts = React.useCallback(() => {
    const params = new URLSearchParams({ limit: "100" });
    if (projectId) params.set("project_id", projectId);
    if (severity) params.set("severity", severity);
    if (unreadOnly) params.set("unread_only", "true");
    api<{ items: AlertItem[] }>(`/api/v1/alerts?${params}`).then((r) => setAlerts(r.items)).catch((e) => setError(e.message));
  }, [projectId, severity, unreadOnly]);
  const loadRules = React.useCallback(() => {
    if (!projectId) { setRules([]); return; }
    api<AlertRule[]>(`/api/v1/projects/${projectId}/alert-rules`).then(setRules).catch(() => {});
  }, [projectId]);
  React.useEffect(() => { if (projects[0] && !projectId) setProjectId(projects[0].id); }, [projects, projectId]);
  React.useEffect(loadAlerts, [loadAlerts]);
  React.useEffect(loadRules, [loadRules]);
  React.useEffect(() => { api<{ email_enabled: boolean; email_address: string | null }>("/api/v1/notification-preferences").then((p) => setPrefs({ email_enabled: p.email_enabled, email_address: p.email_address || "" })).catch(() => {}); }, []);

  const act = async (fn: () => Promise<void>) => { setBusy(true); setError(null); setMsg(null); try { await fn(); } catch (e) { setError(e instanceof Error ? e.message : "Action failed."); } finally { setBusy(false); } };

  const createRule = () => act(async () => {
    const cond = CONDITIONS[form.condition_type];
    const body: Record<string, unknown> = {
      name: form.name, condition_type: form.condition_type, severity: form.severity,
      cooldown_minutes: Number(form.cooldown_minutes || 0), email_enabled: form.email_enabled,
      agent_id: form.agent_id || null,
    };
    if (form.condition_type === "duration_above") body.threshold_value = Number(form.threshold_value) * 1000; // UI seconds -> API ms
    else if (form.condition_type === "consecutive_failures") body.threshold_count = Number(form.threshold_count || 3);
    else if (cond.thresholdLabel) body.threshold_value = Number(form.threshold_value);
    await api(`/api/v1/projects/${projectId}/alert-rules`, { method: "POST", body: JSON.stringify(body) });
    setForm({ name: "", condition_type: "execution_failure", threshold_value: "", threshold_count: "3", agent_id: "", severity: "warning", cooldown_minutes: "60", email_enabled: false });
    loadRules(); setMsg("Alert rule created.");
  });
  const patchRule = (r: AlertRule, patch: Record<string, unknown>) => act(async () => {
    await api(`/api/v1/alert-rules/${r.id}`, { method: "PATCH", body: JSON.stringify(patch) }); loadRules();
  });
  const deleteRule = (r: AlertRule) => { if (confirm(`Delete rule “${r.name}”?`)) act(async () => { await api(`/api/v1/alert-rules/${r.id}`, { method: "DELETE" }); loadRules(); }); };
  const markRead = (a: AlertItem, read: boolean) => act(async () => { await api(`/api/v1/alerts/${a.id}/read`, { method: "PATCH", body: JSON.stringify({ read }) }); loadAlerts(); });
  const markAll = () => act(async () => { await api(`/api/v1/alerts/read-all${projectId ? `?project_id=${projectId}` : ""}`, { method: "POST" }); loadAlerts(); setMsg("All alerts marked as read."); });
  const savePrefs = () => act(async () => { await api("/api/v1/notification-preferences", { method: "PATCH", body: JSON.stringify(prefs) }); setMsg("Notification preferences saved."); });

  const cond = CONDITIONS[form.condition_type];

  return (
    <>
      <PageHeader title="Alerts" description="In-app notifications when your agents fail, slow down, overspend — or go silent. Email is sent only if SMTP is configured on the server."
        action={<ProjectSelect projects={projects} value={projectId} onChange={setProjectId} allLabel="All projects" />} />
      {error && <p className="mb-4 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</p>}
      {msg && <p className="mb-4 rounded-xl bg-emerald-50 px-4 py-3 text-sm text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">{msg}</p>}

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Card><CardHeader title="Notification center" action={<Button size="sm" variant="outline" onClick={markAll} disabled={busy}><Check className="h-3.5 w-3.5" /> Mark all read</Button>} />
            <CardContent>
              <div className="mb-4 flex flex-wrap gap-2">
                <div className="w-44"><Select value={severity} onChange={(e) => setSeverity(e.target.value)}><option value="">Any severity</option><option value="critical">Critical</option><option value="warning">Warning</option><option value="info">Info</option></Select></div>
                <label className="flex items-center gap-2 text-sm text-zinc-600 dark:text-zinc-300"><input type="checkbox" checked={unreadOnly} onChange={(e) => setUnreadOnly(e.target.checked)} /> Unread only</label>
              </div>
              {!alerts ? <Skeleton className="h-40" /> : alerts.length === 0 ? (
                <EmptyState icon={Bell} title="No alerts" description="Alerts you trigger will appear here. Create a rule below — for example, notify on any failed execution." />
              ) : (
                <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
                  {alerts.map((a) => (
                    <li key={a.id} className="flex items-start gap-3 py-3">
                      <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${a.is_read ? "bg-zinc-300" : "bg-red-600"}`} />
                      <div className="min-w-0 flex-1">
                        <p className={`text-sm ${a.is_read ? "text-zinc-600 dark:text-zinc-300" : "font-semibold"}`}>{a.title}</p>
                        <p className="mt-0.5 line-clamp-2 text-xs text-zinc-500">{a.description}</p>
                        <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-zinc-500">
                          <Badge tone={sevTone(a.severity)}>{a.severity}</Badge>
                          {a.agent_name && <span>{a.agent_name}</span>}
                          <span>{fmtDate(a.created_at)}</span>
                          <span>email: {a.email_status}</span>
                          {a.execution_id && <Link href={`/executions/${a.execution_id}`} className="font-medium underline-offset-2 hover:underline">Open execution</Link>}
                          {a.agent_id && <Link href={`/agents/${a.agent_id}`} className="font-medium underline-offset-2 hover:underline">Agent</Link>}
                        </p>
                      </div>
                      <Button size="sm" variant="ghost" onClick={() => markRead(a, !a.is_read)} disabled={busy}>{a.is_read ? "Unread" : "Mark read"}</Button>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent></Card>

          <Card><CardHeader title="Alert rules" description={projectId ? "Rules in the selected project." : "Select a project to manage its rules."} />
            <CardContent className="space-y-3">
              {rules.length === 0 ? <p className="text-sm text-zinc-500">No rules yet in this project.</p> : rules.map((r) => (
                <div key={r.id} className="flex flex-wrap items-center gap-3 rounded-xl border border-zinc-200 px-3 py-2.5 dark:border-zinc-800">
                  <BellRing className="h-4 w-4 text-zinc-400" />
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium">{r.name} <Badge tone={sevTone(r.severity)}>{r.severity}</Badge> {!r.enabled && <Badge tone="zinc">disabled</Badge>}</p>
                    <p className="text-xs text-zinc-500">
                      {CONDITIONS[r.condition_type]?.label || r.condition_type}
                      {r.condition_type === "consecutive_failures" && r.threshold_count ? ` · ${r.threshold_count} in a row` : ""}
                      {r.threshold_value != null && r.condition_type === "duration_above" ? ` · ${(r.threshold_value / 1000)}s` : ""}
                      {r.threshold_value != null && r.condition_type !== "duration_above" ? ` · ${r.threshold_value}` : ""}
                      {` · cooldown ${r.cooldown_minutes}m${r.email_enabled ? " · email on" : ""}`}
                    </p>
                  </div>
                  <Button size="sm" variant="outline" onClick={() => patchRule(r, { enabled: !r.enabled })} disabled={busy}>{r.enabled ? "Disable" : "Enable"}</Button>
                  <Button size="sm" variant="ghost" className="text-red-600" onClick={() => deleteRule(r)} disabled={busy}><Trash2 className="h-3.5 w-3.5" /></Button>
                </div>
              ))}
            </CardContent></Card>
        </div>

        <div className="space-y-4">
          <Card><CardHeader title="New rule" /><CardContent>
            <form onSubmit={(e) => { e.preventDefault(); createRule(); }} className="space-y-3">
              <div><Label>Rule name</Label><Input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Notify on failure" /></div>
              <div><Label>Condition</Label><Select value={form.condition_type} onChange={(e) => setForm({ ...form, condition_type: e.target.value })}>{Object.entries(CONDITIONS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</Select></div>
              {form.condition_type === "consecutive_failures" && <div><Label>Failures in a row</Label><Input type="number" min={1} value={form.threshold_count} onChange={(e) => setForm({ ...form, threshold_count: e.target.value })} /></div>}
              {cond.thresholdLabel && <div><Label>{cond.thresholdLabel} ({cond.unit})</Label><Input required type="number" step="any" min={0} value={form.threshold_value} onChange={(e) => setForm({ ...form, threshold_value: e.target.value })} /></div>}
              <div><Label>Applies to</Label><Select value={form.agent_id} onChange={(e) => setForm({ ...form, agent_id: e.target.value })}><option value="">All agents in project</option>{agents.map((a: Agent) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></div>
              <div className="grid grid-cols-2 gap-3">
                <div><Label>Severity</Label><Select value={form.severity} onChange={(e) => setForm({ ...form, severity: e.target.value })}><option value="info">Info</option><option value="warning">Warning</option><option value="critical">Critical</option></Select></div>
                <div><Label>Cooldown (min)</Label><Input type="number" min={0} value={form.cooldown_minutes} onChange={(e) => setForm({ ...form, cooldown_minutes: e.target.value })} /></div>
              </div>
              <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.email_enabled} onChange={(e) => setForm({ ...form, email_enabled: e.target.checked })} /> Also email me (requires server SMTP)</label>
              <Button type="submit" className="w-full" disabled={busy || !projectId}><Plus className="h-4 w-4" /> Create rule</Button>
            </form>
          </CardContent></Card>

          <Card><CardHeader title="Email preferences" description="Alert emails are only sent when the server has SMTP configured; otherwise alerts show email_status “not_configured”." /><CardContent className="space-y-3">
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={prefs.email_enabled} onChange={(e) => setPrefs({ ...prefs, email_enabled: e.target.checked })} /> Enable email notifications</label>
            <div><Label>Email address</Label><Input type="email" value={prefs.email_address} onChange={(e) => setPrefs({ ...prefs, email_address: e.target.value })} placeholder="you@company.com" /></div>
            <Button variant="outline" onClick={savePrefs} disabled={busy}>Save preferences</Button>
          </CardContent></Card>
        </div>
      </div>
    </>
  );
}
