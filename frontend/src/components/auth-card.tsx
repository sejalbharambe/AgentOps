"use client";
import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AnimatePresence, MotionConfig, motion } from "framer-motion";
import { ArrowLeft, CheckCircle2, Eye, EyeOff, Loader2, AlertCircle } from "lucide-react";
import { Logo } from "@/components/logo";
import { useAuth } from "@/lib/auth";
import { supabaseConfigured } from "@/lib/api";
import { OAuthButtons } from "@/components/auth/oauth-buttons";
import { AuthBrandVisual } from "@/components/auth/brand-visual";

const inputClass =
  "flex h-11 w-full rounded-xl border border-zinc-200 bg-zinc-50/70 px-3.5 text-sm text-zinc-900 placeholder:text-zinc-400 transition-all duration-200 hover:border-zinc-300 focus:border-zinc-900 focus:bg-white focus:outline-none focus:ring-4 focus:ring-zinc-900/5 disabled:cursor-not-allowed disabled:opacity-60 dark:border-zinc-800 dark:bg-zinc-900/60 dark:text-zinc-100 dark:placeholder:text-zinc-500 dark:hover:border-zinc-700 dark:focus:border-zinc-300 dark:focus:bg-zinc-900 dark:focus:ring-zinc-100/10";

const labelClass = "mb-1.5 block text-xs font-medium text-zinc-700 dark:text-zinc-300";

const ease = [0.22, 1, 0.36, 1] as const;

export function AuthCard({ mode }: { mode: "login" | "signup" }) {
  const { login, signup, loginWithOAuth, resetPassword } = useAuth();
  const router = useRouter();
  const isSignup = mode === "signup";

  const [view, setView] = React.useState<"auth" | "forgot">("auth");
  const [name, setName] = React.useState("");
  const [email, setEmail] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [confirmPassword, setConfirmPassword] = React.useState("");
  const [showPassword, setShowPassword] = React.useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [success, setSuccess] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [oauthLoading, setOauthLoading] = React.useState<"google" | "github" | null>(null);

  const anyBusy = busy || Boolean(oauthLoading);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccess(null);

    if (view === "forgot") {
      setBusy(true);
      try {
        await resetPassword(email.trim());
        setSuccess("If an account exists for that email, a password reset link has been sent.");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not send reset email. Please try again.");
      } finally {
        setBusy(false);
      }
      return;
    }

    if (isSignup && password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setBusy(true);
    try {
      if (isSignup) {
        await signup(email.trim(), password, name.trim() || undefined);
      } else {
        await login(email.trim(), password);
      }
      router.push("/dashboard");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  const handleOAuth = async (provider: "google" | "github") => {
    setError(null);
    setSuccess(null);
    setOauthLoading(provider);
    try {
      await loginWithOAuth(provider);
    } catch (err) {
      setError(err instanceof Error ? err.message : `Unable to continue with ${provider}.`);
      setOauthLoading(null);
    }
  };

  const switchView = (next: "auth" | "forgot") => {
    setError(null);
    setSuccess(null);
    setView(next);
  };

  return (
    <MotionConfig reducedMotion="user">
      <div className="grid min-h-screen w-full overflow-x-clip bg-white lg:grid-cols-2 dark:bg-zinc-950">
        {/* Left: Auth Form */}
        <div className="relative flex min-h-screen flex-col justify-between px-6 py-8 sm:px-10 lg:px-14">
          {/* Subtle top-left glow */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute left-1/2 top-0 h-56 w-[420px] -translate-x-1/2 rounded-full bg-zinc-200/40 blur-[90px] dark:bg-zinc-800/25"
          />

          <header className="relative z-10 flex items-center justify-between">
            <Logo />
            <Link
              href={isSignup ? "/login" : "/signup"}
              className="text-xs font-medium text-zinc-500 transition-colors hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
            >
              {isSignup ? "Sign in" : "Create account"}
            </Link>
          </header>

          <main className="relative z-10 mx-auto flex w-full max-w-[380px] flex-1 flex-col justify-center py-10">
            <motion.div
              key={`${mode}-${view}`}
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.4, ease }}
            >
              {view === "forgot" ? (
                <div>
                  <button
                    type="button"
                    onClick={() => switchView("auth")}
                    className="mb-5 inline-flex items-center gap-1.5 text-xs font-medium text-zinc-500 transition-colors hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
                  >
                    <ArrowLeft className="h-3.5 w-3.5" />
                    Back to sign in
                  </button>
                  <h1 className="text-2xl font-semibold tracking-tight text-zinc-900 dark:text-white">
                    Reset your password
                  </h1>
                  <p className="mt-1.5 text-sm text-zinc-500 dark:text-zinc-400">
                    Enter your email and we&apos;ll send you a secure reset link.
                  </p>
                </div>
              ) : (
                <div>
                  <h1 className="text-2xl font-semibold tracking-tight text-zinc-900 dark:text-white">
                    {isSignup ? "Create your account" : "Welcome back"}
                  </h1>
                  <p className="mt-1.5 text-sm text-zinc-500 dark:text-zinc-400">
                    {isSignup
                      ? "Start monitoring your AI agents in minutes."
                      : "Sign in to continue to your workspace."}
                  </p>
                </div>
              )}

              <AnimatePresence mode="wait">
                {error && (
                  <motion.div
                    key="error"
                    initial={{ opacity: 0, y: -6, height: 0 }}
                    animate={{ opacity: 1, y: 0, height: "auto" }}
                    exit={{ opacity: 0, y: -6, height: 0 }}
                    transition={{ duration: 0.22 }}
                    role="alert"
                    className="mt-5 flex items-start gap-2.5 overflow-hidden rounded-xl border border-red-200 bg-red-50/90 px-3.5 py-2.5 text-xs leading-relaxed text-red-700 dark:border-red-900/60 dark:bg-red-950/50 dark:text-red-300"
                  >
                    <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                    <span>{error}</span>
                  </motion.div>
                )}
                {success && (
                  <motion.div
                    key="success"
                    initial={{ opacity: 0, y: -6, height: 0 }}
                    animate={{ opacity: 1, y: 0, height: "auto" }}
                    exit={{ opacity: 0, y: -6, height: 0 }}
                    transition={{ duration: 0.22 }}
                    role="status"
                    className="mt-5 flex items-start gap-2.5 overflow-hidden rounded-xl border border-emerald-200 bg-emerald-50/90 px-3.5 py-2.5 text-xs leading-relaxed text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/50 dark:text-emerald-300"
                  >
                    <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                    <span>{success}</span>
                  </motion.div>
                )}
              </AnimatePresence>

              <form onSubmit={handleSubmit} className="mt-6 space-y-4" noValidate={false}>
                {view === "auth" && isSignup && (
                  <motion.div
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.35, delay: 0.04, ease }}
                  >
                    <label htmlFor="auth-name" className={labelClass}>
                      Full name
                    </label>
                    <input
                      id="auth-name"
                      type="text"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      placeholder="Ada Lovelace"
                      autoComplete="name"
                      disabled={anyBusy}
                      className={inputClass}
                    />
                  </motion.div>
                )}

                <motion.div
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.35, delay: isSignup ? 0.08 : 0.04, ease }}
                >
                  <label htmlFor="auth-email" className={labelClass}>
                    Email
                  </label>
                  <input
                    id="auth-email"
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@company.com"
                    autoComplete="email"
                    disabled={anyBusy}
                    className={inputClass}
                  />
                </motion.div>

                {view === "auth" && (
                  <motion.div
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.35, delay: isSignup ? 0.12 : 0.08, ease }}
                  >
                    <div className="mb-1.5 flex items-center justify-between">
                      <label htmlFor="auth-password" className="text-xs font-medium text-zinc-700 dark:text-zinc-300">
                        Password
                      </label>
                      {!isSignup && (
                        <button
                          type="button"
                          onClick={() => switchView("forgot")}
                          className="text-xs font-medium text-zinc-500 transition-colors hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
                        >
                          Forgot password?
                        </button>
                      )}
                    </div>
                    <div className="relative">
                      <input
                        id="auth-password"
                        type={showPassword ? "text" : "password"}
                        required
                        minLength={8}
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        placeholder={isSignup ? "At least 8 characters" : "Enter your password"}
                        autoComplete={isSignup ? "new-password" : "current-password"}
                        disabled={anyBusy}
                        className={`${inputClass} pr-10`}
                      />
                      <button
                        type="button"
                        onClick={() => setShowPassword((v) => !v)}
                        aria-label={showPassword ? "Hide password" : "Show password"}
                        disabled={anyBusy}
                        className="absolute inset-y-0 right-0 flex w-10 items-center justify-center text-zinc-400 transition-colors hover:text-zinc-700 focus-visible:outline-none dark:text-zinc-500 dark:hover:text-zinc-200"
                      >
                        {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                      </button>
                    </div>
                  </motion.div>
                )}

                {view === "auth" && isSignup && (
                  <motion.div
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.35, delay: 0.16, ease }}
                  >
                    <label htmlFor="auth-confirm-password" className={labelClass}>
                      Confirm password
                    </label>
                    <div className="relative">
                      <input
                        id="auth-confirm-password"
                        type={showConfirmPassword ? "text" : "password"}
                        required
                        minLength={8}
                        value={confirmPassword}
                        onChange={(e) => setConfirmPassword(e.target.value)}
                        placeholder="Re-enter your password"
                        autoComplete="new-password"
                        disabled={anyBusy}
                        className={`${inputClass} pr-10`}
                      />
                      <button
                        type="button"
                        onClick={() => setShowConfirmPassword((v) => !v)}
                        aria-label={showConfirmPassword ? "Hide confirm password" : "Show confirm password"}
                        disabled={anyBusy}
                        className="absolute inset-y-0 right-0 flex w-10 items-center justify-center text-zinc-400 transition-colors hover:text-zinc-700 focus-visible:outline-none dark:text-zinc-500 dark:hover:text-zinc-200"
                      >
                        {showConfirmPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                      </button>
                    </div>
                  </motion.div>
                )}

                <motion.button
                  type="submit"
                  disabled={anyBusy}
                  whileHover={anyBusy ? undefined : { y: -1 }}
                  whileTap={anyBusy ? undefined : { scale: 0.985 }}
                  className="mt-1 flex h-11 w-full items-center justify-center gap-2 rounded-full bg-zinc-900 px-4 text-sm font-medium text-white shadow-[0_1px_2px_rgba(16,24,40,0.12)] transition-all duration-200 hover:bg-zinc-800 hover:shadow-[0_6px_18px_rgba(16,24,40,0.14)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900/25 focus-visible:ring-offset-2 active:scale-[0.985] disabled:pointer-events-none disabled:opacity-60 dark:bg-white dark:text-zinc-900 dark:hover:bg-zinc-100 dark:focus-visible:ring-white/30 dark:focus-visible:ring-offset-zinc-950"
                >
                  {busy && <Loader2 className="h-4 w-4 animate-spin" />}
                  <span>
                    {view === "forgot"
                      ? busy
                        ? "Sending link…"
                        : "Send reset link"
                      : isSignup
                        ? busy
                          ? "Creating account…"
                          : "Create Account"
                        : busy
                          ? "Signing in…"
                          : "Sign In"}
                  </span>
                </motion.button>
              </form>

              {view === "auth" && (
                <>
                  <div className="my-6 flex items-center gap-3">
                    <div className="h-px flex-1 bg-zinc-200 dark:bg-zinc-800" />
                    <span className="text-[11px] font-medium uppercase tracking-[0.08em] text-zinc-400 dark:text-zinc-500">
                      OR CONTINUE WITH
                    </span>
                    <div className="h-px flex-1 bg-zinc-200 dark:bg-zinc-800" />
                  </div>

                  <OAuthButtons
                    disabled={busy}
                    loadingProvider={oauthLoading}
                    onSelect={handleOAuth}
                  />

                  <p className="mt-7 text-center text-sm text-zinc-500 dark:text-zinc-400">
                    {isSignup ? (
                      <>
                        Already have an account?{" "}
                        <Link
                          href="/login"
                          className="font-medium text-zinc-900 underline-offset-4 transition-colors hover:underline dark:text-white"
                        >
                          Sign in
                        </Link>
                      </>
                    ) : (
                      <>
                        Don&apos;t have an account?{" "}
                        <Link
                          href="/signup"
                          className="font-medium text-zinc-900 underline-offset-4 transition-colors hover:underline dark:text-white"
                        >
                          Create an account
                        </Link>
                      </>
                    )}
                  </p>
                </>
              )}
            </motion.div>
          </main>

          <footer className="relative z-10 flex items-center justify-between text-[11px] text-zinc-400 dark:text-zinc-500">
            <span>
              {supabaseConfigured
                ? "Secured with Supabase Auth"
                : "AgentOps Authentication"}
            </span>
            <div className="flex items-center gap-4">
              <Link href="/privacy" className="transition-colors hover:text-zinc-700 dark:hover:text-zinc-300">
                Privacy
              </Link>
              <Link href="/terms" className="transition-colors hover:text-zinc-700 dark:hover:text-zinc-300">
                Terms
              </Link>
            </div>
          </footer>
        </div>

        {/* Right: Branded Observability Visual (Desktop) */}
        <AuthBrandVisual />
      </div>
    </MotionConfig>
  );
}
