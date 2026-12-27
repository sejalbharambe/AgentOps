"use client";
import * as React from "react";
import { useRouter } from "next/navigation";
import { api, getToken, setToken, supabase, supabaseConfigured, type User } from "./api";

interface AuthCtx { user: User | null; loading: boolean; login: (e: string, p: string) => Promise<void>; signup: (e: string, p: string, n?: string) => Promise<void>; logout: () => Promise<void>; refresh: () => Promise<void> }
const Ctx = React.createContext<AuthCtx>({ user: null, loading: true, login: async () => {}, signup: async () => {}, logout: async () => {}, refresh: async () => {} });
export const useAuth = () => React.useContext(Ctx);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = React.useState<User | null>(null);
  const [loading, setLoading] = React.useState(true);
  const router = useRouter();

  const refresh = React.useCallback(async () => {
    try {
      if (supabaseConfigured) {
        const me = await api<User>("/api/v1/me"); setUser(me); return;
      }
      if (!getToken()) { setUser(null); return; }
      setUser(await api<User>("/api/v1/me"));
    } catch { setUser(null); if (!supabaseConfigured) setToken(null); }
  }, []);

  React.useEffect(() => { refresh().finally(() => setLoading(false)); }, [refresh]);

  const login = async (email: string, password: string) => {
    if (supabaseConfigured && supabase) {
      const { error } = await supabase.auth.signInWithPassword({ email, password });
      if (error) throw new Error(error.message);
    } else {
      const r = await api<{ access_token: string }>("/api/v1/auth/login", { method: "POST", body: JSON.stringify({ email, password }) });
      setToken(r.access_token);
    }
    await refresh();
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
    await refresh();
  };

  const logout = async () => {
    if (supabaseConfigured && supabase) await supabase.auth.signOut();
    setToken(null); setUser(null); router.push("/"); router.refresh();
  };

  return <Ctx.Provider value={{ user, loading, login, signup, logout, refresh }}>{children}</Ctx.Provider>;
}
