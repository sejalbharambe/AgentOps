"use client";
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Logo } from "@/components/logo";
import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/field";
import { useAuth } from "@/lib/auth";
import { supabaseConfigured } from "@/lib/api";

export function AuthCard({ mode }: { mode: "login" | "signup" }) {
  const { login, signup } = useAuth();
  const router = useRouter();
  const [email, setEmail] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [name, setName] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const isSignup = mode === "signup";

  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setError(null); setBusy(true);
    try {
      if (isSignup) await signup(email, password, name || undefined); else await login(email, password);
      router.push("/dashboard"); router.refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Something went wrong. Please try again."); }
    finally { setBusy(false); }
  };

  return (
    <div className="flex min-h-screen items-center justify-center px-4 py-10">
      <div className="w-full max-w-sm">
        <div className="mb-8 text-center"><Logo /></div>
        <div className="rounded-2xl border border-zinc-200 bg-white p-6 shadow-card dark:border-zinc-800 dark:bg-zinc-900">
          <h1 className="text-lg font-semibold">{isSignup ? "Create your account" : "Welcome back"}</h1>
          <p className="mt-1 text-sm text-zinc-500">{isSignup ? "Start monitoring your AI agents in minutes." : "Log in to your AgentOps dashboard."}</p>
          {error && <div className="mt-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>}
          <form onSubmit={submit} className="mt-5 space-y-4">
            {isSignup && <div><Label>Full name</Label><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Ada Lovelace" autoComplete="name" /></div>}
            <div><Label>Email</Label><Input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" autoComplete="email" /></div>
            <div><Label>Password</Label><Input type="password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} placeholder={isSignup ? "At least 8 characters" : "Your password"} autoComplete={isSignup ? "new-password" : "current-password"} /></div>
            <Button type="submit" className="w-full" disabled={busy}>{busy ? "Please wait…" : isSignup ? "Create account" : "Log in"}</Button>
          </form>
          <p className="mt-4 text-center text-sm text-zinc-500">
            {isSignup ? <>Already have an account? <Link className="font-medium text-zinc-900 underline-offset-2 hover:underline dark:text-white" href="/login">Log in</Link></>
              : <>No account yet? <Link className="font-medium text-zinc-900 underline-offset-2 hover:underline dark:text-white" href="/signup">Sign up</Link></>}
          </p>
        </div>
        <p className="mt-4 text-center text-xs text-zinc-400">
          {supabaseConfigured ? "Authentication powered by Supabase Auth." : "Authentication via the AgentOps API. Configure Supabase in production for managed auth."}
        </p>
      </div>
    </div>
  );
}
