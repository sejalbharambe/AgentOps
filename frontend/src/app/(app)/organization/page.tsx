"use client";
import * as React from "react";
import { Check, Copy, MailPlus, Plus, Trash2, Users } from "lucide-react";
import { api, fmtDate, type Invitation, type Organization, type OrgMember } from "@/lib/api";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge, Input, Label, Select, Skeleton } from "@/components/ui/field";
import { EmptyState, PageHeader } from "@/components/shared";

export default function OrganizationPage() {
  const [orgs, setOrgs] = React.useState<Organization[] | null>(null);
  const [orgId, setOrgId] = React.useState("");
  const [members, setMembers] = React.useState<OrgMember[]>([]);
  const [invitations, setInvitations] = React.useState<Invitation[]>([]);
  const [error, setError] = React.useState<string | null>(null);
  const [msg, setMsg] = React.useState<string | null>(null);
  const [newOrg, setNewOrg] = React.useState("");
  const [invite, setInvite] = React.useState({ email: "", role: "member" });
  const [inviteToken, setInviteToken] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [joinToken, setJoinToken] = React.useState("");

  const act = async (fn: () => Promise<void>) => { setBusy(true); setError(null); setMsg(null); try { await fn(); } catch (e) { setError(e instanceof Error ? e.message : "Action failed."); } finally { setBusy(false); } };

  const loadOrgs = React.useCallback(() => {
    api<Organization[]>("/api/v1/organizations").then((os) => {
      setOrgs(os);
      if (!orgId) { const p = os.find((o) => o.is_personal) || os[0]; if (p) setOrgId(p.id); }
    }).catch((e) => setError(e.message));
  }, [orgId]);
  React.useEffect(loadOrgs, [loadOrgs]);

  React.useEffect(() => {
    if (!orgId) return;
    api<OrgMember[]>(`/api/v1/organizations/${orgId}/members`).then(setMembers).catch(() => setMembers([]));
    api<Invitation[]>(`/api/v1/organizations/${orgId}/invitations`).then(setInvitations).catch(() => setInvitations([]));
  }, [orgId]);

  const current = orgs?.find((o) => o.id === orgId);
  const role = current?.role || "member";
  const canAdmin = role === "owner" || role === "admin";

  const createOrg = () => act(async () => {
    await api("/api/v1/organizations", { method: "POST", body: JSON.stringify({ name: newOrg.trim() }) });
    setNewOrg(""); loadOrgs(); setMsg("Organization created — you're the owner. Create projects in it from Connect Agent or the API (organization_id).");
  });
  const sendInvite = () => act(async () => {
    const r = await api<Invitation>(`/api/v1/organizations/${orgId}/invitations`, { method: "POST", body: JSON.stringify(invite) });
    setInvite({ email: "", role: "member" });
    setInviteToken(r.invitation_token || null);
    setInvitations((prev) => [r, ...prev]);
  });
  const revokeInvite = (inv: Invitation) => act(async () => {
    await api(`/api/v1/organizations/${orgId}/invitations/${inv.id}`, { method: "DELETE" });
    setInvitations((prev) => prev.map((i) => i.id === inv.id ? { ...i, status: "revoked" } : i));
  });
  const changeRole = (m: OrgMember, r: string) => act(async () => {
    await api(`/api/v1/organizations/${orgId}/members/${m.id}`, { method: "PATCH", body: JSON.stringify({ role: r }) });
    setMembers((prev) => prev.map((x) => x.id === m.id ? { ...x, role: r } : x));
  });
  const removeMember = (m: OrgMember) => { if (confirm(`Remove ${m.email || "this member"} from the organization?`)) act(async () => {
    await api(`/api/v1/organizations/${orgId}/members/${m.id}`, { method: "DELETE" });
    setMembers((prev) => prev.filter((x) => x.id !== m.id));
  }); };
  const acceptInvite = () => act(async () => {
    await api("/api/v1/organizations/accept-invitation", { method: "POST", body: JSON.stringify({ token: joinToken.trim() }) });
    setJoinToken(""); loadOrgs(); setMsg("Joined the organization.");
  });

  return (
    <>
      <PageHeader title="Organization" description="Teams share projects, telemetry, usage, and billing. Your personal organization (created at signup) owns your solo projects." />
      {error && <p className="mb-4 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</p>}
      {msg && <p className="mb-4 rounded-xl bg-emerald-50 px-4 py-3 text-sm text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">{msg}</p>}
      {!orgs ? <Skeleton className="h-80" /> : (
        <div className="grid gap-4 lg:grid-cols-3">
          <div className="space-y-4">
            <Card><CardHeader title="Your organizations" /><CardContent className="space-y-2">
              {orgs.map((o) => (
                <button key={o.id} onClick={() => { setOrgId(o.id); setInviteToken(null); }} className={`flex w-full items-center justify-between rounded-xl border px-3 py-2.5 text-left ${o.id === orgId ? "border-zinc-900 dark:border-white" : "border-zinc-200 dark:border-zinc-800"}`}>
                  <span><span className="block text-sm font-medium">{o.name}</span><span className="block text-xs text-zinc-500">{o.member_count ?? 0} members · {o.project_count ?? 0} projects</span></span>
                  <span className="flex gap-1">{o.is_personal && <Badge tone="zinc">personal</Badge>}<Badge tone={o.role === "owner" ? "amber" : o.role === "admin" ? "blue" : "zinc"}>{o.role}</Badge></span>
                </button>
              ))}
              <div className="flex gap-2 pt-2">
                <Input placeholder="New organization name" value={newOrg} onChange={(e) => setNewOrg(e.target.value)} />
                <Button onClick={createOrg} disabled={busy || !newOrg.trim()}><Plus className="h-4 w-4" /> Create</Button>
              </div>
            </CardContent></Card>

            <Card><CardHeader title="Join with an invitation" description="Paste an invitation token someone shared with you." /><CardContent className="flex gap-2">
              <Input placeholder="Invitation token" value={joinToken} onChange={(e) => setJoinToken(e.target.value)} className="font-mono text-xs" />
              <Button variant="outline" onClick={acceptInvite} disabled={busy || joinToken.trim().length < 10}>Join</Button>
            </CardContent></Card>
          </div>

          <div className="space-y-4 lg:col-span-2">
            {current ? (
              <>
                <Card><CardHeader title={`Members — ${current.name}`} description={`Joined roles: owner manages billing + members, admin manages members/projects, member views data.`} /><CardContent className="space-y-2">
                  {members.map((m) => (
                    <div key={m.id} className="flex flex-wrap items-center gap-3 rounded-xl border border-zinc-200 px-3 py-2.5 dark:border-zinc-800">
                      <Users className="h-4 w-4 text-zinc-400" />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-medium">{m.display_name || m.email}</p>
                        <p className="text-xs text-zinc-500">{m.email} · joined {fmtDate(m.created_at)}</p>
                      </div>
                      {role === "owner" && m.role !== "owner" ? (
                        <Select value={m.role} onChange={(e) => changeRole(m, e.target.value)} className="w-28"><option value="member">member</option><option value="admin">admin</option></Select>
                      ) : <Badge tone={m.role === "owner" ? "amber" : m.role === "admin" ? "blue" : "zinc"}>{m.role}</Badge>}
                      {canAdmin && m.role !== "owner" && m.profile_id !== undefined && (
                        <Button size="sm" variant="ghost" className="text-red-600" onClick={() => removeMember(m)} disabled={busy}><Trash2 className="h-3.5 w-3.5" /></Button>
                      )}
                    </div>
                  ))}
                  {members.length === 0 && <p className="text-sm text-zinc-500">No members loaded.</p>}
                </CardContent></Card>

                <Card><CardHeader title="Invitations" description="Tokens expire in 7 days and are shown once — share the token with your teammate out-of-band (invitation email delivery is not configured by default)." /><CardContent className="space-y-4">
                  {canAdmin ? (
                    <form onSubmit={(e) => { e.preventDefault(); sendInvite(); }} className="flex flex-wrap items-end gap-2">
                      <div className="min-w-52 flex-1"><Label>Teammate email</Label><Input type="email" required value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} placeholder="teammate@company.com" /></div>
                      <div className="w-36"><Label>Role</Label><Select value={invite.role} onChange={(e) => setInvite({ ...invite, role: e.target.value })}><option value="member">member</option><option value="admin">admin</option></Select></div>
                      <Button type="submit" disabled={busy || !invite.email.trim()}><MailPlus className="h-4 w-4" /> Invite</Button>
                    </form>
                  ) : <p className="text-sm text-zinc-500">Only owners/admins can invite members.</p>}
                  {inviteToken && (
                    <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 dark:border-amber-900 dark:bg-amber-950/40">
                      <p className="text-sm font-medium text-amber-800 dark:text-amber-200">Copy this invitation token now — it won't be shown again. Share it securely with your teammate.</p>
                      <div className="mt-2 flex items-center gap-2">
                        <code className="flex-1 break-all rounded-lg bg-white px-3 py-2 font-mono text-xs dark:bg-zinc-900">{inviteToken}</code>
                        <Button size="sm" variant="outline" onClick={async () => { await navigator.clipboard.writeText(inviteToken); }}><Copy className="h-3.5 w-3.5" /> Copy</Button>
                        <Button size="sm" variant="ghost" onClick={() => setInviteToken(null)}><Check className="h-3.5 w-3.5" /></Button>
                      </div>
                    </div>
                  )}
                  {invitations.length === 0 ? <p className="text-sm text-zinc-500">No invitations yet.</p> : (
                    <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
                      {invitations.map((inv) => (
                        <li key={inv.id} className="flex items-center gap-3 py-2.5 text-sm">
                          <span className="flex-1 truncate">{inv.email} <Badge tone={inv.role === "admin" ? "blue" : "zinc"}>{inv.role}</Badge> <Badge tone={inv.status === "pending" ? "amber" : inv.status === "accepted" ? "green" : "zinc"}>{inv.status}</Badge></span>
                          <span className="text-xs text-zinc-400">{fmtDate(inv.created_at)}</span>
                          {canAdmin && inv.status === "pending" && <Button size="sm" variant="ghost" className="text-red-600" onClick={() => revokeInvite(inv)} disabled={busy}>Revoke</Button>}
                        </li>
                      ))}
                    </ul>
                  )}
                </CardContent></Card>
              </>
            ) : <EmptyState icon={Users} title="No organization selected" description="Create or select an organization to manage members." />}
          </div>
        </div>
      )}
    </>
  );
}
