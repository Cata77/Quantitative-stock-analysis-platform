import type { Run } from "../api/types";
import * as f from "../format";

/** Bar for a z-score clipped to ±3; a missing score shows "—", never an empty bar meaning zero. */
export function ZScore({ value, label, compact = false }: { value: number | null | undefined; label: string; compact?: boolean }) {
  if (f.isMissing(value)) return <span className="faint" aria-label={`${label}: lipsește`}>{f.MISSING}</span>;
  if (compact) return <span className={`mono ${value >= 0 ? "z-pos" : "z-neg"}`} aria-label={`${label}: ${f.score(value)}`}>{f.score(value)}</span>;
  const width = Math.min(Math.abs(value), 3) / 3 * 50;
  return (
    <span className="row" style={{ gap: 8, flexWrap: "nowrap" }}>
      <span className="zbar" aria-hidden="true"><span className={value >= 0 ? "pos" : "neg"} style={{ width: `${width}%` }} /></span>
      <span className="mono" aria-label={`${label}: ${f.score(value)}`}>{f.score(value)}</span>
    </span>
  );
}

export function PercentileBar({ value }: { value: number | null | undefined }) {
  if (f.isMissing(value)) return <span className="faint">{f.MISSING}</span>;
  return (
    <span className="row" style={{ gap: 8, flexWrap: "nowrap" }}>
      <span className="bar" aria-hidden="true"><span style={{ width: `${Math.max(0, Math.min(100, value))}%` }} /></span>
      <span className="mono">{f.percentile(value)}</span>
    </span>
  );
}

export function EligibilityBadge({ eligible, momentumOnly, status, profile }: {
  eligible: boolean; momentumOnly?: boolean; status?: string | null; profile?: string;
}) {
  if (!eligible) return <span className="badge bad">Exclus</span>;
  if (momentumOnly) {
    const why = profile && profile !== "GENERAL" ? "Profil contabil nesuportat" : "Value și Quality lipsesc";
    return <span className="badge accent" title={`${why}: scorul folosește numai momentum`}>Numai momentum</span>;
  }
  if (status === "PARTIAL") return <span className="badge warn" title="Scor din componentele disponibile">Parțial</span>;
  return <span className="badge ok">Complet</span>;
}

/** Large figure in the summary column; the decimals are dimmed. A missing value stays "—". */
export function Amount({ text, label }: { text: string; label?: string }) {
  const cut = text.lastIndexOf(",");
  return (
    <div className="amount" aria-label={label ? `${label}: ${text}` : undefined}>
      {cut > 0 ? <>{text.slice(0, cut)}<span className="dec">{text.slice(cut)}</span></> : text}
    </div>
  );
}

/** What the results mean, in user terms: economic date, publication, freshness, research status. */
export function PublicationContext({ run, freshness, ageDays, maximumAgeDays }: {
  run: Run; freshness?: string; ageDays?: number | null; maximumAgeDays?: number;
}) {
  return (
    <>
      <div className="summary-block">
        <p className="section-label">Publicația afișată<span className="spacer" /><span className="note">model {run.modelVersion}</span></p>
        <div className="row" style={{ marginBottom: 8 }}>
          {freshness === "STALE"
            ? <span className="badge warn">Veche: {ageDays} zile (max. {maximumAgeDays})</span>
            : freshness === "CURRENT" ? <span className="badge ok">Actuală: {ageDays} zile</span> : null}
        </div>
        <div className="summary-row"><span>Data economică</span><span>{f.date(run.asOfDate)}</span></div>
        <p className="summary-note">Prețuri la închidere, {f.dateTime(run.marketCutoff)}</p>
        <div className="summary-row"><span>Informații până la</span><span>{f.dateTime(run.knowledgeCutoff)}</span></div>
        <div className="summary-row"><span>Publicată</span><span>{f.dateTime(run.publishedAt)}</span></div>
        <p className="summary-note">{f.publicationType(run.publicationType)}</p>
      </div>
      <div className="summary-block">
        <div className="stat-label">Instrumente scorate</div>
        <Amount text={f.count(run.scoredCount)} />
        <p className="summary-note">din {f.count(run.expectedCount)} în univers · {f.count(run.excludedCount)} excluse</p>
      </div>
      <div className="summary-block">
        <div className="summary-row stacked"><span>Statutul modelului</span><span>{f.modelStatus(run.modelStatus)}</span></div>
        <p className="summary-note">
          Scorurile sunt rezultate de cercetare, nu recomandări de investiții. ID publicație: <span className="mono">{run.id}</span>
        </p>
      </div>
    </>
  );
}
