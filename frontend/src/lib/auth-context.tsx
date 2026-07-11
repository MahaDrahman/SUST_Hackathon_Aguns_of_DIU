'use client';

import { createContext, useContext, useCallback, useSyncExternalStore, type ReactNode } from 'react';

const BASE = '/api/v1';
const STORAGE_KEY = 'agun_admin';
const AUTH_CHANGE_EVENT = 'agun-auth-change';

interface User {
  id: number;
  name: string;
  phone: string;
  role: string;
  area: string | null;
}

interface AuthState {
  token: string | null;
  user: User | null;
  initialized: boolean;
  login: (phone: string, password: string) => Promise<void>;
  logout: () => void;
  authedApi: <T = unknown>(path: string, opts?: RequestInit) => Promise<T>;
}

const AuthContext = createContext<AuthState | null>(null);

function subscribeToAuth(callback: () => void) {
  window.addEventListener('storage', callback);
  window.addEventListener(AUTH_CHANGE_EVENT, callback);
  return () => {
    window.removeEventListener('storage', callback);
    window.removeEventListener(AUTH_CHANGE_EVENT, callback);
  };
}

function getStoredAuth() {
  return localStorage.getItem(STORAGE_KEY);
}

function getServerAuth() {
  return null;
}

function getClientInitialized() {
  return true;
}

function getServerInitialized() {
  return false;
}

function notifyAuthChanged() {
  window.dispatchEvent(new Event(AUTH_CHANGE_EVENT));
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const saved = useSyncExternalStore(subscribeToAuth, getStoredAuth, getServerAuth);
  const initialized = useSyncExternalStore(() => () => {}, getClientInitialized, getServerInitialized);
  let token: string | null = null;
  let user: User | null = null;

  if (saved) {
    try {
      const parsed = JSON.parse(saved);
      token = typeof parsed.token === 'string' ? parsed.token : null;
      user = parsed.user ?? null;
    } catch {
      // Invalid saved sessions are treated as logged out.
    }
  }

  const save = (token: string, user: User) => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ token, user }));
    notifyAuthChanged();
  };

  const login = useCallback(async (phone: string, password: string) => {
    const res = await fetch(`${BASE}/users/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ phoneNumber: phone, password }),
    });
    const json = await res.json();
    if (!res.ok || !json.success) throw new Error(json.error || 'Login failed');
    if (json.data.user.role !== 'admin') throw new Error('Admin access required');
    save(json.data.token, json.data.user);
  }, []);

  const logout = useCallback(() => {
    localStorage.removeItem(STORAGE_KEY);
    notifyAuthChanged();
  }, []);

  const authedApi = useCallback(async <T = unknown>(path: string, opts?: RequestInit): Promise<T> => {
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (token) headers['Authorization'] = `Bearer ${token}`;
    const res = await fetch(`${BASE}${path}`, { ...opts, headers: { ...headers, ...opts?.headers as Record<string, string> } });
    const json = await res.json();
    if (!res.ok) {
      if (res.status === 401 || res.status === 403) logout();
      throw new Error(json.error || 'Request failed');
    }
    return json.data;
  }, [token, logout]);

  return (
    <AuthContext.Provider value={{ token, user, initialized, login, logout, authedApi }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
