import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { Brand } from "../components/Layout";

function AuthFrame({ title, intro, children }: { title: string; intro: string; children: React.ReactNode }) {
  return (
    <main id="content" className="auth-wrap">
      <div className="auth-card">
        <Brand />
        <h1>{title}</h1>
        <p className="lead" style={{ marginBottom: 20 }}>{intro}</p>
        <div className="card">{children}</div>
      </div>
    </main>
  );
}

export function LoginPage() {
  const { session, login, expired, acknowledgeExpiry } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? "/rankings";
  const registered = (location.state as { registered?: string } | null)?.registered;
  const [username, setUsername] = useState(registered ?? "");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (session) return <Navigate to={from} replace />;

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(username, password);
      acknowledgeExpiry();
      navigate(from, { replace: true });
    } catch (e) {
      setError(e instanceof ApiError && e.status === 401 ? "Utilizator sau parolă greșite."
        : e instanceof ApiError ? e.message : "Autentificarea a eșuat.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthFrame title="Autentificare" intro="Clasamentul publicat al companiilor din S&P 500 și Nasdaq-100, cu explicațiile fiecărui scor.">
      {expired && <p className="notice warn" role="status"><strong>Sesiunea a expirat.</strong> Autentifică-te din nou; filtrele sunt păstrate.</p>}
      {registered && <p className="notice" role="status">Contul <strong>{registered}</strong> a fost creat. Autentifică-te.</p>}
      <form onSubmit={submit} className="stack" noValidate>
        <div>
          <label htmlFor="username">Utilizator</label>
          <input id="username" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required />
        </div>
        <div>
          <label htmlFor="password">Parolă</label>
          <input id="password" type="password" autoComplete="current-password" value={password}
            onChange={(e) => setPassword(e.target.value)} required />
        </div>
        {error && <p className="field-error" role="alert">{error}</p>}
        <button className="button primary block" type="submit" disabled={busy || !username || !password}>
          {busy ? "Se verifică…" : "Intră în cont"}
        </button>
        <p className="faint">Nu ai cont? <Link to="/register">Creează unul</Link>. Sesiunea durează cel mult cât tokenul emis (implicit 15 minute) și se închide odată cu tabul.</p>
      </form>
    </AuthFrame>
  );
}

export function RegisterPage() {
  const { session } = useAuth();
  const navigate = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  if (session) return <Navigate to="/rankings" replace />;

  const local: Record<string, string> = {};
  if (username && !/^[A-Za-z0-9._-]{3,50}$/.test(username)) local.username = "3–50 caractere: litere, cifre, punct, liniuță sau underscore.";
  if (password && (password.length < 12 || password.length > 72)) local.password = "Parola are între 12 și 72 de caractere.";

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (Object.keys(local).length) return;
    setBusy(true);
    setErrors({});
    try {
      const user = await api.register(username, password);
      navigate("/login", { state: { registered: user.username } });
    } catch (e) {
      if (e instanceof ApiError && e.kind === "conflict") setErrors({ username: "Numele de utilizator este deja folosit." });
      else if (e instanceof ApiError && Object.keys(e.violations).length) setErrors(e.violations);
      else setErrors({ form: e instanceof ApiError ? e.message : "Înregistrarea a eșuat." });
    } finally {
      setBusy(false);
    }
  }

  const shown = { ...errors, ...local };
  return (
    <AuthFrame title="Cont nou" intro="Contul păstrează deținerile tale. Parolele sunt stocate numai ca hash BCrypt.">
      <form onSubmit={submit} className="stack" noValidate>
        <div>
          <label htmlFor="new-username">Utilizator</label>
          <input id="new-username" autoComplete="username" value={username} aria-invalid={!!shown.username}
            aria-describedby={shown.username ? "username-error" : undefined} onChange={(e) => setUsername(e.target.value)} />
          {shown.username && <p id="username-error" className="field-error">{shown.username}</p>}
        </div>
        <div>
          <label htmlFor="new-password">Parolă (minimum 12 caractere)</label>
          <input id="new-password" type="password" autoComplete="new-password" value={password} aria-invalid={!!shown.password}
            aria-describedby={shown.password ? "password-error" : undefined} onChange={(e) => setPassword(e.target.value)} />
          {shown.password && <p id="password-error" className="field-error">{shown.password}</p>}
        </div>
        {shown.form && <p className="field-error" role="alert">{shown.form}</p>}
        <button className="button primary block" type="submit" disabled={busy || !username || !password || Object.keys(local).length > 0}>
          {busy ? "Se creează…" : "Creează contul"}
        </button>
        <p className="faint">Ai deja cont? <Link to="/login">Autentificare</Link></p>
      </form>
    </AuthFrame>
  );
}
