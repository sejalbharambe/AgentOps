"use client";
import * as React from "react";
import { KeyRound, Plus, RotateCw, Trash2 } from "lucide-react";
import { api, fmtDate, type ApiKeyInfo, type Project, type User } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Badge, Input, Label, Skeleton } from "@/components/ui/field";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/shared";

export default function SettingsPage() {
  const { user, refresh } = useAuth();
  const [projects, setProjects] = React.useState<Project[] | null>(null);
  const [keysByProject, setKeysByProject] = React.useState<Record<string, ApiKeyInfo[]>>({});
  const [newKeys, setNewKeys] = React.useState<Record<string, string>>({});
  const [displayName, setDisplayName] = React.useState("");
  const [pw, setPw] = React.useState({ current: "", next: "" });
  const [newProject, setNewProject] = React.useState("");
  const [msg, setMsg] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  React.useEffect(() => { if (user) setDisplayName(user.display_name || ""); }, [user]);
  const loadProjects = React.useCallback(async () => {
    const ps = await api<Project[]>("/api/v1/projects"); setProjects(ps);
    for (const p of ps) {
      api<ApiKeyInfo[]>(`/api/v1/projects/${p.id}/api-keys`).then((ks) => setKeysByProject((prev) => ({ ...prev, [p.id]: ks }))).catch(() => {});
    }
  }, []);
  React.useEffect(() => { loadProjects().catch((e) => setError(e.message)); }, [loadProjects]);

  const act = async (fn: () => Promise<void>) => { setBusy(true); setError(null); setMsg(null); try { await fn(); } catch (e) { setError(e instanceof Error ? e.message : "Something went wrong."); } finally { setBusy(false); } };

  const saveProfile = () => act(async () => { await api("/api/v1/me", { method: "PATCH", body: JSON.stringify({ display_name: displayName }) }); await refresh(); setMsg("Profile saved."); });
  const changePassword = () => act(async () => { await api("/api/v1/me/password", { method: "POST", body: JSON.stringify({ current_password: pw.current, new_password: pw.next }) }); setPw({ current: "", next: "" }); setMsg("Password updated."); });
  const createProject = () => act(async () => { await api("/api/v1/projects", { method: "POST", body: JSON.stringify({ name: newProject }) }); setNewProject(""); await loadProjects(); setMsg("Project created."); });
  const patchProject = (p: Project, name: string) => act(async () => { await api(`/api/v1/projects/${p.id}`, { method: "PATCH", body: JSON.stringify({ name, description: p.description || "" }) }); await loadProjects(); });
  const deleteProject = (p: Project) => { if (confirm(`Delete project “${p.name}” and all its agents, keys and executions?`)) act(async () => { await api(`/api/v1/projects/${p.id}`, { method: "DELETE" }); await loadProjectsReport(); }); };
  const loadProjectsReport = loadProjects;

  const createKey = (pid: string) => act(async () => {
    const r = await api<{ api_key: string; id: string }>(`/api/v1/projects/${pid}/api-keys`, { method: "POST", body: JSON.stringify({ name: "Settings key" }) });
    setNewKeys((prev) => ({ ...prev, [pid]: r.api_key })); await loadProjects();
  });
  const revokeKey = (k: ApiKeyInfo) => { if (confirm("Revoke this API key? Agents using it will stop reporting.")) act(async () => { await api(`/api/v1/projects/${k.project_id}/api-keys/${k.id}/revoke`, { method: "POST" }); await loadProjects(); }); };
  const rotateKey = (k: ApiKeyInfo) => act(async () => {
    const r = await api<{ api_key: string }>(`/api/v1/projects/${k.project_id}/api-keys/${k.id}/rotate`, { method: "POST" });
    setNewKeys((prev) => ({ ...prev, [k.project_id]: r.api_key })); await loadProjects(); setMsg("Key rotated — the old key is revoked. Store the new key now.");
  });

  return (
    <>
      <PageHeader title="Settings" description="Profile, projects and ingestion API keys." />
      {msg && <p className="mb-4 rounded-xl bg-emerald-50 px-4 py-3 text-sm text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">{msg}</p>}
      {error && <p className="mb-4 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</p>}

      <div className="space-y-4">
        <Card><CardHeader title="Profile" /><CardContent className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div><Label>Display name</Label><Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} /></div>
            <div><Label>Email</Label><Input value={user?.email || ""} disabled /></div>
          </div>
          <p className="text-xs text-zinc-500">Authentication mode: {user?.auth_mode === "supabase" ? "Supabase Auth" : "AgentOps account (configure Supabase for managed auth in production)"} · Member since {fmtDate(user?.created_at)}</p>
          <Button onClick={saveProfile} disabled={busy}>Save profile</Button>
        </CardContent></Card>

        {user?.auth_mode !== "supabase" && (
          <Card><CardHeader title="Change password" /><CardContent className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <div><Label>Current password</Label><Input type="password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} autoComplete="current-password" /></div>
              <div><Label>New password</Label><Input type="password" value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} placeholder="At least 8 characters" autoComplete="new-password" /></div>
            </div>
            <Button variant="outline" onClick={changePassword} disabled={busy || !pw.current || pw.next.length < 8}>Update password</Button>
          </CardContent></Card>
        )}

        <Card><CardHeader title="Projects" description="Each project has its own agents, executions and API keys." /><CardContent className="space-y-4">
          <div className="flex flex-wrap gap-2"><Input className="w-64" placeholder="New project name" value={newProject} onChange={(e) => setNewProject(e.target.value)} /><Button variant="outline" onClick={createProject} disabled={busy || !newProject.trim()}><Plus className="h-4 w-4" /> Create project</Button></div>
          {!projects ? <Skeleton className="h-24" /> : projects.length === 0 ? <p className="text-sm text-zinc-500">No projects yet.</p> : projects.map((p) => (
            <ProjectRow key={p.id} project={p} onSave={(name) => patchProject(p, name)} onDelete={() => deleteProject(p)} />
          ))}
        </CardContent></Card>

        <Card><CardHeader title="API keys" description="Ingestion keys are hashed at rest; the full key is shown only once, at creation or rotation." /><CardContent className="space-y-6">
          {!projects ? <Skeleton className="h-24" /> : projects.length === 0 ? <p className="text-sm text-zinc-500">Create a project first — keys belong to a project.</p> : projects.map((p) => (
            <div key={p.id} className="rounded-xl border border-zinc-200 p-4 dark:border-zinc-800">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="flex items-center gap-2 text-sm font-semibold"><KeyRound className="h-4 w-4" />{p.name}</p>
                <Button size="sm" onClick={() => createKey(p.id)} disabled={busy}><Plus className="h-3.5 w-3.5" /> New key</Button>
              </div>
              {newKeys[p.id] && (
                <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 dark:border-amber-900 dark:bg-amber-950/40">
                  <p className="text-xs font-medium text-amber-800 dark:text-amber-200">Copy now — shown only once:</p>
                  <code className="mt-1 block break-all font-mono text-sm">{newKeys[p.id]}</code>
                </div>
              )}
              <div className="mt-3 space-y-2">
                {(keysByProject[p.id] || []).map((k) => (
                  <div key={k.id} className="flex flex-wrap items-center gap-3 rounded-lg bg-zinc-50 px-3 py-2 text-sm dark:bg-zinc-800/60">
                    <span className="font-medium">{k.name}</span>
                    <code className="font-mono text-xs text-zinc-500">{k.key_prefix}…</code>
                    {k.revoked_at ? <Badge tone="red">revoked</Badge> : <Badge tone="green">active</Badge>}
                    <span className="text-xs text-zinc-500">created {fmtDate(k.created_at)} · last used {k.last_used_at ? fmtDate(k.last_used_at) : "never"}</span>
                    {!k.revoked_at && <span className="ml-auto flex gap-1">
                      <Button size="sm" variant="outline" onClick={() => rotateKey(k)} disabled={busy}><RotateCw className="h-3.5 w-3.5" /> Rotate</Button>
                      <Button size="sm" variant="ghost" onClick={() => revokeKey(k)} disabled={busy} className="text-red-600"><Trash2 className="h-3.5 w-3.5" /> Revoke</Button>
                    </span>}
                  </div>
                ))}
                {keysByProject[p.id]?.length === 0 && <p className="text-sm text-zinc-500">No keys for this project yet.</p>}
              </div>
            </div>
          ))}
          <p className="text-xs leading-relaxed text-zinc-500">Treat agent inputs/outputs as potentially sensitive. Avoid sending secrets or personal data unless you’ve configured redaction (<code>redact=True</code> in the SDK) and your data-handling policy allows it. Never embed keys in frontend code.</p>
        </CardContent></Card>
      </div>
    </>
  );
}

function ProjectRow({ project, onSave, onDelete }: { project: Project; onSave: (n: string) => void; onDelete: () => void }) {
  const [name, setName] = React.useState(project.name);
  React.useEffect(() => setName(project.name), [project.name]);
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-xl border border-zinc-200 px-3 py-2.5 dark:border-zinc-800">
      <Input className="w-56" value={name} onChange={(e) => setName(e.target.value)} aria-label="Project name" />
      <span className="text-xs text-zinc-500">{project.agent_count ?? 0} agents · {project.execution_count ?? 0} executions</span>
      <span className="ml-auto flex gap-2">
        <Button size="sm" variant="outline" onClick={() => onSave(name)} disabled={!name.trim() || name === project.name}>Save</Button>
        <Button size="sm" variant="ghost" className="text-red-600" onClick={onDelete}><Trash2 className="h-3.5 w-3.5" /> Delete</Button>
      </span>
    </div>
  );
}
