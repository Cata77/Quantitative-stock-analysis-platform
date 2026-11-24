// Session strategy (P2c): the access token lives in sessionStorage only (closed tab = logged out),
// expires at the server's expiresAt, and is dropped on the first 401. The API has no refresh or
// server-side logout, so "Deconectare" only forgets the token in this browser.

const KEY = "quant.session.v1";

export interface Session {
  token: string;
  expiresAt: string;
  username: string;
}

type Listener = (session: Session | null, reason?: "expired" | "logout") => void;
const listeners = new Set<Listener>();

export function readSession(now: number = Date.now()): Session | null {
  const raw = sessionStorage.getItem(KEY);
  if (!raw) return null;
  try {
    const session = JSON.parse(raw) as Session;
    if (!session.token || !session.expiresAt || Date.parse(session.expiresAt) <= now) {
      sessionStorage.removeItem(KEY);
      return null;
    }
    return session;
  } catch {
    sessionStorage.removeItem(KEY);
    return null;
  }
}

export function saveSession(session: Session): void {
  sessionStorage.setItem(KEY, JSON.stringify(session));
  listeners.forEach((l) => l(session));
}

export function clearSession(reason: "expired" | "logout" = "logout"): void {
  const had = sessionStorage.getItem(KEY) !== null;
  sessionStorage.removeItem(KEY);
  if (had) listeners.forEach((l) => l(null, reason));
}

export function onSessionChange(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function millisecondsLeft(session: Session, now: number = Date.now()): number {
  return Date.parse(session.expiresAt) - now;
}
