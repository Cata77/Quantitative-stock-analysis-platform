import { useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";

export function Brand() {
  return (
    <NavLink to="/" className="brand" aria-label="Quant Platform, pagina principală">
      <span className="brand-mark" aria-hidden="true">
        {Array.from({ length: 9 }, (_, i) => <i key={i} />)}
      </span>
      <span className="brand-text">
        <strong>QUANT</strong>
        <span>PLATFORM</span>
      </span>
    </NavLink>
  );
}

/** Small stroke icons drawn inline; no third-party icon assets. */
const ICONS: Record<string, ReactNode> = {
  rankings: <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />,
  sectors: <><rect x="3" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="3" width="7" height="7" rx="1.5" /><rect x="3" y="14" width="7" height="7" rx="1.5" /><rect x="14" y="14" width="7" height="7" rx="1.5" /></>,
  performance: <><path d="M3 17l5-5 4 3 8-9" /><path d="M15 6h5v5" /></>,
  holdings: <><path d="M3 7h18v13H3z" /><path d="M8 7V4h8v3" /></>,
  about: <><circle cx="12" cy="12" r="9" /><path d="M12 11v6M12 7.5v.5" /></>,
  logout: <><path d="M15 4h4v16h-4" /><path d="M10 8l-4 4 4 4M6 12h10" /></>,
};

export function Icon({ name }: { name: keyof typeof ICONS }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor"
      strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{ICONS[name]}</svg>
  );
}

/** Breadcrumb, title with an optional status chip, and right-aligned actions. */
export function PageHeader({ crumbs, title, chip, actions, children }: {
  crumbs?: { label: string; to?: string }[]; title: ReactNode; chip?: ReactNode; actions?: ReactNode; children?: ReactNode;
}) {
  return (
    <header className="page-header">
      <div className="page-header-main">
        {crumbs && crumbs.length > 0 && (
          <nav aria-label="Breadcrumb" className="crumbs">
            {crumbs.map((c, i) => (
              <span key={c.label}>
                {i > 0 && <span className="crumb-sep" aria-hidden="true">›</span>}
                {c.to ? <Link to={c.to}>{c.label}</Link> : <span>{c.label}</span>}
              </span>
            ))}
          </nav>
        )}
        <div className="page-title">
          <h1>{title}</h1>
          {chip}
        </div>
        {children && <div className="page-sub">{children}</div>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  );
}

export function Layout() {
  const { session, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();
  const close = () => setOpen(false);
  const initials = (session?.username ?? "?").slice(0, 2).toUpperCase();
  return (
    <div className="shell">
      <a href="#content" className="skip-link">Sari la conținut</a>
      <aside className="sidebar">
        <div className="sidebar-top">
          <Brand />
          <button className="button small menu-button" aria-expanded={open} aria-controls="main-nav"
            onClick={() => setOpen((o) => !o)}>Meniu</button>
        </div>
        <nav id="main-nav" className={`nav${open ? " open" : ""}`} aria-label="Navigare principală">
          <p className="nav-group">Analiză</p>
          <NavLink to={{ pathname: "/rankings", search: location.pathname === "/rankings" ? location.search : "" }} onClick={close}>
            <Icon name="rankings" />Clasament</NavLink>
          <NavLink to="/sectors" onClick={close}><Icon name="sectors" />Sectoare</NavLink>
          <NavLink to="/performance" onClick={close}><Icon name="performance" />Randament</NavLink>
          <p className="nav-group">Cont</p>
          <NavLink to="/holdings" onClick={close}><Icon name="holdings" />Portofoliu</NavLink>
          <p className="nav-group">Metodologie</p>
          <NavLink to="/about" onClick={close}><Icon name="about" />Despre scoruri</NavLink>
        </nav>
        {session && (
          <div className="user">
            <span className="avatar" aria-hidden="true">{initials}</span>
            <span className="who">
              <strong>{session.username}</strong>
              <span>Utilizator</span>
            </span>
            <button className="icon-button" onClick={() => { logout(); navigate("/login"); }}
              aria-label="Deconectare" title="Deconectare"><Icon name="logout" /></button>
          </div>
        )}
      </aside>
      <main id="content" tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  );
}
