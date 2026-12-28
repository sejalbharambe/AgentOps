"use client";
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AlertCircle, Loader2 } from "lucide-react";
import { Logo } from "@/components/logo";
import { supabase, supabaseConfigured } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function AuthCallbackPage() {
  const router = useRouter();
  const { refresh } = useAuth();
  const [error, setError] = React.useState<string | null>(null);
  const startedRef = React.useRef(false);

  React.useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;
    let cancelled = false;

    async function completeAuth() {
      if (!supabaseConfigured || !supabase) {
        if (!cancelled) setError("Supabase Auth is not configured in this environment.");
        return;
      }

      const params = new URLSearchParams(window.location.search);
      const oauthError = params.get("error_description") || params.get("error");
      if (oauthError) {
        if (!cancelled) setError(oauthError);
        return;
      }

      // First check if Supabase's detectSessionInUrl already established a session
      let { data: { session }, error: sessionError } = await supabase.auth.getSession();
      if (sessionError) {
        if (!cancelled) setError(sessionError.message);
        return;
      }

      // If no session yet and a PKCE code is in the query string, exchange it once
      const code = params.get("code");
      if (!session && code) {
        const { data: exchanged, error: exchangeError } = await supabase.auth.exchangeCodeForSession(code);
        if (exchangeError) {
          // Re-check in case another listener completed the exchange concurrently
          const retry = await supabase.auth.getSession();
          if (retry.data.session) {
            session = retry.data.session;
          } else {
            if (!cancelled) setError(exchangeError.message);
            return;
          }
        } else {
          session = exchanged.session;
        }
      }

      if (!session) {
        if (!cancelled) setError("No active authentication session was found. Please try signing in again.");
        return;
      }

      // Verify backend profile/org hydration succeeds before entering /dashboard
      const me = await refresh({ throwOnError: true });
      if (!me) {
        if (!cancelled) setError("Signed in with OAuth, but failed to load your AgentOps profile.");
        return;
      }

      if (!cancelled) {
        router.replace("/dashboard");
        router.refresh();
      }
    }

    completeAuth().catch((err) => {
      if (!cancelled) {
        setError(err instanceof Error ? err.message : "Authentication could not be completed.");
      }
    });

    return () => {
      cancelled = true;
    };
  }, [refresh, router]);

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-white px-6 py-12 dark:bg-zinc-950">
      <div className="w-full max-w-sm text-center">
        <div className="mb-8 flex justify-center">
          <Logo />
        </div>

        {error ? (
          <div className="rounded-2xl border border-red-200 bg-red-50/80 p-6 text-left dark:border-red-900/60 dark:bg-red-950/40">
            <div className="flex items-start gap-3">
              <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-red-600 dark:text-red-400" />
              <div>
                <h1 className="text-sm font-semibold text-red-900 dark:text-red-200">
                  Sign-in could not be completed
                </h1>
                <p className="mt-1 text-xs leading-relaxed text-red-700 dark:text-red-300">
                  {error}
                </p>
              </div>
            </div>
            <Link
              href="/login"
              className="mt-5 flex h-10 w-full items-center justify-center rounded-full bg-zinc-900 text-xs font-medium text-white transition-colors hover:bg-zinc-800 dark:bg-white dark:text-zinc-900 dark:hover:bg-zinc-100"
            >
              Back to Sign In
            </Link>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-3">
            <Loader2 className="h-6 w-6 animate-spin text-zinc-900 dark:text-white" />
            <h1 className="text-base font-semibold tracking-tight text-zinc-900 dark:text-white">
              Completing sign in…
            </h1>
            <p className="text-sm text-zinc-500 dark:text-zinc-400">
              Setting up your workspace session.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
