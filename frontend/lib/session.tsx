'use client';

// Signed-in state for the whole app. The session itself is an HttpOnly cookie
// the browser never exposes to JavaScript; /auth/me tells us who is signed in
// and hands back the CSRF token that state-changing requests must echo.

import { createContext, useCallback, useContext, useMemo, type ReactNode } from 'react';
import useSWR from 'swr';
import { apiFetch, apiSend, type ApiError } from '@/lib/api';

export type User = { id: number; email: string; display_name: string | null; created_at: string };
type MeResponse = { user: User | null; csrf_token?: string };

type SessionValue = {
  user: User | null;
  csrf: string | null;
  loading: boolean;
  error: ApiError | undefined;
  refresh: () => Promise<unknown>;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, displayName?: string) => Promise<void>;
  logout: () => Promise<void>;
  /** Authenticated mutation with the CSRF header attached. */
  send: <T>(method: 'POST' | 'PUT' | 'DELETE', path: string, body?: unknown) => Promise<T>;
};

const SessionContext = createContext<SessionValue | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const me = useSWR<MeResponse, ApiError>('/auth/me', (p: string) => apiFetch<MeResponse>(p), {
    revalidateOnFocus: true,
    shouldRetryOnError: false,
  });
  const csrf = me.data?.csrf_token ?? null;

  const login = useCallback(async (email: string, password: string) => {
    const res = await apiSend<MeResponse>('POST', '/auth/login', { email, password });
    await me.mutate(res, { revalidate: false });
  }, [me]);

  const register = useCallback(async (email: string, password: string, displayName?: string) => {
    const res = await apiSend<MeResponse>('POST', '/auth/register', { email, password, display_name: displayName || null });
    await me.mutate(res, { revalidate: false });
  }, [me]);

  const logout = useCallback(async () => {
    try {
      await apiSend('POST', '/auth/logout', undefined, csrf);
    } finally {
      await me.mutate({ user: null }, { revalidate: false });
    }
  }, [me, csrf]);

  const send = useCallback(<T,>(method: 'POST' | 'PUT' | 'DELETE', path: string, body?: unknown) => apiSend<T>(method, path, body, csrf), [csrf]);

  const value = useMemo<SessionValue>(() => ({
    user: me.data?.user ?? null,
    csrf,
    loading: me.isLoading,
    error: me.error,
    refresh: () => me.mutate(),
    login,
    register,
    logout,
    send,
  }), [me, csrf, login, register, logout, send]);

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error('useSession must be used inside <SessionProvider>');
  return ctx;
}
