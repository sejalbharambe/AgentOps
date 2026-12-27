"use client";
import * as React from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { BarChart3, Bell, Bot, Cable, Coins, CreditCard, LayoutDashboard, Lightbulb, ListOrdered, LogOut, Settings, TriangleAlert, Users, Workflow } from "lucide-react";
import { Logo } from "@/components/logo";
import { ThemeToggle } from "@/components/theme";
import { useAuth } from "@/lib/auth";
import { Skeleton } from "@/components/ui/field";
import { api } from "@/lib/api";

const NAV_GROUPS = [
  { label: "Monitor", items: [
    { href: "/dashboard", label: "Overview", icon: LayoutDashboard },
    { href: "/agents", label: "Agents", icon: Bot },
    { href: "/executions", label: "Executions", icon: ListOrdered },
    { href: "/traces", label: "Traces", icon: Workflow },
    { href: "/compare", label: "Compare Agents", icon: BarChart3 },
    { href: "/alerts", label: "Alerts", icon: Bell },
  ] },
  { label: "Intelligence", items: [
    { href: "/insights", label: "Insights", icon: Lightbulb },
    { href: "/anomalies", label: "Anomalies", icon: TriangleAlert },
    { href: "/cost-intelligence", label: "Cost Intelligence", icon: Coins },
  ] },
  { label: "Workspace", items: [
    { href: "/connect", label: "Connect Agent", icon: Cable },
    { href: "/organization", label: "Organization", icon: Users },
    { href: "/billing", label: "Billing & Usage", icon: CreditCard },
    { href: "/settings", label: "Settings", icon: Settings },
  ] },
];
const NAV = NAV_GROUPS.flatMap((g) => g.items);

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { user, loading, logout } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const [unread, setUnread] = React.useState(0);
  React.useEffect(() => { if (!loading && !user) router.replace("/login"); }, [loading, user, router]);
  React.useEffect(() => {
    if (!user) return;
    const load = () => api<{ count: number }>("/api/v1/alerts/unread-count").then((r) => setUnread(r.count)).catch(() => {});
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, [user, pathname]);
  if (loading || !user) return <div className="mx-auto max-w-3xl space-y-3 p-6"><Skeleton className="h-10 w-48" /><Skeleton className="h-64 w-full" /></div>;

  const isActive = (href: string) => pathname === href || pathname.startsWith(href + "/");
  return (
    <div className="flex min-h-screen">
      {/* Sidebar (desktop) */}
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-zinc-200 px-4 py-5 lg:flex dark:border-zinc-800">
        <div className="px-2"><Logo href="/dashboard" /></div>
        <nav className="mt-8 space-y-5 overflow-y-auto">
          {NAV_GROUPS.map((g) => (
            <div key={g.label}>
              <p className="px-3 pb-1.5 text-[11px] font-semibold tracking-wider text-zinc-400 uppercase">{g.label}</p>
              <div className="space-y-1">
                {g.items.map((n) => (
                  <Link key={n.href} href={n.href} aria-current={isActive(n.href) ? "page" : undefined} className={`flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium ${isActive(n.href) ? "bg-zinc-100 text-zinc-900 dark:bg-zinc-800 dark:text-white" : "text-zinc-600 hover:bg-zinc-50 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-900 dark:hover:text-white"}`}>
                    <n.icon className="h-4 w-4" />{n.label}
                    {n.href === "/alerts" && unread > 0 && <span className="ml-auto rounded-full bg-red-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">{unread > 99 ? "99+" : unread}</span>}
                  </Link>
                ))}
              </div>
            </div>
          ))}
        </nav>
        <div className="mt-auto space-y-3">
          <div className="rounded-xl border border-zinc-200 p-3 dark:border-zinc-800">
            <p className="text-xs font-medium">Observing your agents</p>
            <p className="mt-1 text-xs leading-relaxed text-zinc-500">Executions arrive via SDK or HTTP ingestion keys.</p>
            <Link href="/connect" className="mt-2 inline-block text-xs font-medium underline-offset-2 hover:underline">Connect an agent →</Link>
          </div>
          <div className="flex items-center gap-2 px-2">
            <div className="min-w-0 flex-1"><p className="truncate text-sm font-medium">{user.display_name || user.email}</p><p className="truncate text-xs text-zinc-500">{user.email}</p></div>
            <ThemeToggle />
            <button onClick={logout} aria-label="Log out" className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-zinc-200 text-zinc-600 hover:bg-zinc-100 dark:border-zinc-800 dark:hover:bg-zinc-800"><LogOut className="h-4 w-4" /></button>
          </div>
        </div>
      </aside>

      <div className="min-w-0 flex-1">
        {/* Top bar (mobile / tablet) */}
        <header className="sticky top-0 z-30 border-b border-zinc-200 bg-white/90 backdrop-blur lg:hidden dark:border-zinc-800 dark:bg-zinc-950/90">
          <div className="flex h-14 items-center justify-between px-4">
            <Logo href="/dashboard" />
            <div className="flex items-center gap-2"><ThemeToggle /><button onClick={logout} aria-label="Log out" className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-zinc-200 dark:border-zinc-800"><LogOut className="h-4 w-4" /></button></div>
          </div>
          <nav className="flex gap-1 overflow-x-auto px-3 pb-2" aria-label="Primary">
            {NAV.map((n) => (
              <Link key={n.href} href={n.href} aria-current={isActive(n.href) ? "page" : undefined} className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg px-3 py-1.5 text-sm font-medium ${isActive(n.href) ? "bg-zinc-100 dark:bg-zinc-800" : "text-zinc-600 dark:text-zinc-400"}`}>{n.label}
                {n.href === "/alerts" && unread > 0 && <span className="rounded-full bg-red-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">{unread > 99 ? "99+" : unread}</span>}
              </Link>
            ))}
          </nav>
        </header>
        <main className="mx-auto w-full max-w-7xl px-4 py-6 sm:px-6 sm:py-8">{children}</main>
      </div>
    </div>
  );
}
