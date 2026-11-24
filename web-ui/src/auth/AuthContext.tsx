import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "../api/client";
import { clearSession, millisecondsLeft, onSessionChange, readSession, saveSession, type Session } from "./session";

interface AuthState {
  session: Session | null;
  /** Set when the session ended without the user logging out (expiry or 401). */
  expired: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => void;
  acknowledgeExpiry: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(() => readSession());
  const [expired, setExpired] = useState(false);

  useEffect(() => onSessionChange((next, reason) => {
    setSession(next);
    if (!next && reason === "expired") setExpired(true);
  }), []);

  // Expire exactly at expiresAt, even when no request is made meanwhile.
  useEffect(() => {
    if (!session) return;
    const left = millisecondsLeft(session);
    const timer = window.setTimeout(() => clearSession("expired"), Math.max(0, Math.min(left, 2_147_000_000)));
    return () => window.clearTimeout(timer);
  }, [session]);

  const login = useCallback(async (username: string, password: string) => {
    const token = await api.login(username, password);
    setExpired(false);
    saveSession({ token: token.accessToken, expiresAt: token.expiresAt, username: username.trim().toLowerCase() });
  }, []);

  const logout = useCallback(() => {
    setExpired(false);
    clearSession("logout");
  }, []);

  const value = useMemo(() => ({ session, expired, login, logout, acknowledgeExpiry: () => setExpired(false) }),
    [session, expired, login, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth outside AuthProvider");
  return value;
}
