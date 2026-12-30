import { createContext, useCallback, useContext, useEffect, useState } from "react";

const TOKEN = "pgw.session";
export const session = {
  get: () => sessionStorage.getItem(TOKEN),
  set: (t: string | null) => (t ? sessionStorage.setItem(TOKEN, t) : sessionStorage.removeItem(TOKEN)),
};

export async function call(path: string, init: RequestInit & { json?: unknown } = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = session.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.json !== undefined) headers.set("Content-Type", "application/json");
  const res = await fetch(path, { ...init, headers, body: init.json !== undefined ? JSON.stringify(init.json) : init.body });
  if (res.status === 401 && token && !path.endsWith("/login")) {
    session.set(null);
    location.reload();
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new Error(body?.error?.message ?? `Request failed (${res.status})`);
  }
  return res;
}

export const api = async <T = any>(path: string, method = "GET", json?: unknown): Promise<T> =>
  (await call(path, { method, json })).json();

export function qs(params: Record<string, unknown>) {
  const entries = Object.entries(params).filter(([, v]) => v !== "" && v !== null && v !== undefined);
  return entries.length ? "?" + new URLSearchParams(entries.map(([k, v]) => [k, String(v)])) : "";
}

export interface Me {
  email: string; role: string; tenant_id: string | null; permissions: string[];
  tenants: { id: string; name: string }[]; demo_mode: boolean; environment: string;
}
export const AppContext = createContext<{ me: Me; tenant: string; dark: boolean }>(null as never);
export const useApp = () => useContext(AppContext);
export const useCan = () => {
  const { me } = useApp();
  return (p: string) => me.permissions.includes(p);
};

/** Fetch with loading/error state; `interval` polls quietly. */
export function useLoad<T = any>(path: string | null, interval?: number) {
  const [state, set] = useState<{ data?: T; error?: string; loading: boolean }>({ loading: true });
  const reload = useCallback(async () => {
    if (!path) return;
    try {
      const data = await api<T>(path);
      set({ data, loading: false });
    } catch (e) {
      set((s) => ({ data: s.data, loading: false, error: (e as Error).message }));
    }
  }, [path]);
  useEffect(() => {
    set({ loading: true });
    reload();
    if (!interval) return;
    const timer = setInterval(reload, interval);
    return () => clearInterval(timer);
  }, [reload, interval]);
  return { ...state, reload };
}

export const fmt = {
  num: (v: number | null | undefined) => (v === null || v === undefined ? "—" : v.toLocaleString()),
  ms: (v: number | null | undefined) =>
    v === null || v === undefined ? "—" : v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${v.toFixed(v < 10 ? 1 : 0)} ms`,
  pct: (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${v.toFixed(1)}%`),
  time: (v: string) => new Date(v).toLocaleString(),
};
