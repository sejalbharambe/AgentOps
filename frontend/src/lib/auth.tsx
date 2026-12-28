"use client";
import * as React from "react";
import { useRouter } from "next/navigation";
import { api, getToken, setToken, supabase, supabaseConfigured, type User } from "./api";

interface AuthCtx {
  user: User | null;
  loading: boolean;
  login: (e: string, p: string) => Promise<void>;
  signup: (e: string, p: string, n?: string) => Promise<void>;
  loginWithOAuth: (provider: "google" | "github") => Promise<void>;
  resetPassword: (email: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: (opts?: { throwOnError?: boolean }) => Promise<User | null>;
}
const Ctx = React.createContext<AuthCtx>({
  user: null,
  loading: true,
  login: async () => {},
  signup: async () => {},
  loginWithOAuth: async () => {},
  resetPassword: async () => {},
  logout: async () => {},
  refresh: async () => null,
});
export const useAuth = () => React.useContext(Ctx);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = React.useState<User | null>(null);
  const [loading, setLoading] = React.useState(true);
  const router = useRouter();

  const refresh = React.useCallback(async (opts?: { throwOnError?: boolean }): Promise<User | null> => {
    try {
      if (supabaseConfigured) {
        const me = await api<User>("/api/v1/me");
        setUser(me);
        return me;
      }
      if (!getToken()) {
        setUser(null);
        return null;
      }
      const me = await api<User>("/api/v1/me");
      setUser(me);
      return me;
    } catch (err) {
      setUser(null);
      if (!supabaseConfigured) setToken(null);
      if (opts?.throwOnError) throw err;
      return null;
    }
  }, []);

  React.useEffect(() => {
    refresh().finally(() => setLoading(false));
    if (supabaseConfigured && supabase) {
      const { data: { subscription } } = supabase.auth.onAuthStateChange((event) => {
        if (event === "SIGNED_IN" || event === "TOKEN_REFRESHED") {
          refresh();
        } else if (event === "SIGNED_OUT") {
          setUser(null);
        }
      });
      return () => subscription.unsubscribe();
    }
  }, [refresh]);

  const login = async (email: string, password: string) => {
    if (supabaseConfigured && supabase) {
      const { error } = await supabase.auth.signInWithPassword({ email, password });
      if (error) throw new Error(error.message);
    } else {
      const r = await api<{ access_token: string }>("/api/v1/auth/login", { method: "POST", body: JSON.stringify({ email, password }) });
      setToken(r.access_token);
    }
    const me = await refresh({ throwOnError: true });
    if (!me) throw new Error("Signed in, but failed to load your AgentOps profile.");
  };

  const signup = async (email: string, password: string, name?: string) => {
    if (supabaseConfigured && supabase) {
      const { data, error } = await supabase.auth.signUp({ email, password, options: { data: { display_name: name } } });
      if (error) throw new Error(error.message);
      if (!data.session) throw new Error("Account created. Check your email to confirm, then log in.");
    } else {
      const r = await api<{ access_token: string }>("/api/v1/auth/signup", { method: "POST", body: JSON.stringify({ email, password, display_name: name }) });
      setToken(r.access_token);
    }
    const me = await refresh({ throwOnError: true });
    if (!me) throw new Error("Account created, but failed to load your AgentOps profile.");
  };

  const loginWithOAuth = async (provider: "google" | "github") => {
    if (!supabaseConfigured || !supabase) {
      throw new Error("OAuth sign-in requires Supabase Auth to be configured in this environment.");
    }
    const redirectTo = `${window.location.origin}/auth/callback`;
    const { error } = await supabase.auth.signInWithOAuth({
      provider,
      options: { redirectTo },
    });
    if (error) throw new Error(error.message);
  };

  const resetPassword = async (email: string) => {
    if (!supabaseConfigured || !supabase) {
      throw new Error("Password reset emails require Supabase Auth to be configured. Contact your workspace admin for local accounts.");
    }
    const redirectTo = `${window.location.origin}/login`;
    const { error } = await supabase.auth.resetPasswordForEmail(email, { redirectTo });
    if (error) throw new Error(error.message);
  };

  const logout = async () => {
    if (supabaseConfigured && supabase) await supabase.auth.signOut();
    setToken(null); setUser(null); router.push("/"); router.refresh();
  };

  return <Ctx.Provider value={{ user, loading, login, signup, loginWithOAuth, resetPassword, logout, refresh }}>{children}</Ctx.Provider>;
}
