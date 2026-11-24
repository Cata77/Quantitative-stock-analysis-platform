import { Link, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { SectorComparison, SectorMember } from "../api/types";
import { EligibilityBadge, PercentileBar, ZScore } from "../components/Scores";
import { PageHeader } from "../components/Layout";
import { Empty, ErrorState, Loading, useAsync } from "../components/States";
import * as f from "../format";

/** The pinned run, or the latest complete publication when the address has none. */
function usePublication(): { runId: string | undefined; error: unknown; loading: boolean } {
  const [params] = useSearchParams();
  const pinned = params.get("runId") ?? undefined;
  const latest = useAsync(() => (pinned ? Promise.resolve(pinned) : api.rankings({ size: 1 }).then((p) => p.run?.id)), [pinned]);
  return { runId: pinned ?? latest.data, error: latest.error, loading: latest.loading && !pinned };
}

export function SectorsPage() {
  const publication = usePublication();
  const sectors = useAsync(() => (publication.runId ? api.sectors(publication.runId) : Promise.resolve(null)), [publication.runId]);
  if (publication.error || sectors.error) return <ErrorState error={publication.error ?? sectors.error} onRetry={sectors.reload} />;
  if (publication.loading || sectors.loading && !sectors.data) return <div className="card"><Loading /></div>;
  if (!publication.runId || !sectors.data) return <Empty title="Nu există încă o publicație completă" />;
  return (
    <>
      <PageHeader crumbs={[{ label: "Analiză" }, { label: "Sectoare" }]} title="Comparație pe sector">
        Companiile cu profil general sunt normalizate în sectorul lor. Băncile, asigurătorii, REIT-urile și
        profilurile neverificate sunt scorate numai pe momentum și sunt clasate separat.
      </PageHeader>
      <div className="grid grid-3">
        {sectors.data.map((s) => (
          <Link key={s.sector} className="card" style={{ color: "inherit", textDecoration: "none" }}
            to={`/sectors/${encodeURIComponent(s.sector)}?runId=${publication.runId}`}>
            <h3>{s.sector}</h3>
            <div className="kpi-value" style={{ marginBottom: 10 }}>{s.members} <span className="faint">membri</span></div>
            <div className="row">
              <span className="badge ok">{s.general} profil general</span>
              {s.members - s.general > 0 && <span className="badge accent">{s.members - s.general} numai momentum</span>}
              {s.general < 20 && <span className="badge warn">eșantion mic</span>}
            </div>
          </Link>
        ))}
      </div>
    </>
  );
}

const WARNINGS: Record<string, string> = {
  PUBLISHED_SCORES_NOT_RECALCULATED: "Scorurile publicate nu sunt recalculate pentru sector; rangul în sector este o ordonare a aceleiași publicații.",
  PEER_GROUP_SMALLER_THAN_SECTOR: "Grupul de normalizare (profil general) este mai mic decât sectorul.",
  PRICE_ONLY_MEMBERS_RANKED_SEPARATELY: "Membrii scorați numai pe momentum sunt clasați separat.",
};

function warningText(code: string): string {
  if (WARNINGS[code]) return WARNINGS[code];
  const [head, detail] = code.split(":");
  if (head === "SMALL_SAMPLE") return `Eșantion mic în grupul ${detail === "GENERAL" ? "profil general" : "numai momentum"} (sub 20 de eligibili).`;
  if (head === "FALLBACK_NORMALIZATION") return `${f.metricLabel(detail)}: unele valori sunt normalizate față de tot profilul, nu față de sector.`;
  if (head === "NO_OBSERVATIONS") return `${f.metricLabel(detail)}: nicio valoare disponibilă în sector.`;
  return code;
}

export function SectorPage() {
  const { sector = "" } = useParams();
  const publication = usePublication();
  const comparison = useAsync(() => (publication.runId ? api.sector(sector, publication.runId) : Promise.resolve(null)),
    [sector, publication.runId]);
  if (publication.error || comparison.error) return <ErrorState error={publication.error ?? comparison.error} onRetry={comparison.reload} />;
  if (!comparison.data) return <div className="card"><Loading rows={6} /></div>;
  const c = comparison.data;
  const general = c.members.filter((m) => m.comparisonGroup === "GENERAL");
  const priceOnly = c.members.filter((m) => m.comparisonGroup === "PRICE_ONLY");
  return (
    <>
      <PageHeader crumbs={[{ label: "Sectoare", to: `/sectors?runId=${c.publication.runId}` }, { label: c.sector }]}
        title={c.sector} chip={<span className="chip">Model {c.publication.modelVersion}</span>}>
        Publicația din {f.date(c.publication.asOfDate)}
      </PageHeader>
      <div className="panel">
        <div className="panel-section">
          <p className="section-label">Populație</p>
          <div className="kpis">
            <div className="kpi"><div className="kpi-label">Membri</div><div className="kpi-value">{c.population.members}</div>
              <div className="kpi-note">în sector</div></div>
            <div className="kpi"><div className="kpi-label">Grup de normalizare</div><div className="kpi-value">{c.population.peerGroupMembers}</div>
              <div className="kpi-note">profil general</div></div>
            {Object.entries(c.population.profiles).map(([p, n]) => (
              <div className="kpi" key={p}><div className="kpi-label">{f.profileLabel(p)}</div><div className="kpi-value">{n}</div>
                <div className="kpi-note">profil contabil</div></div>
            ))}
          </div>
          {c.warnings.length > 0 && (
            <ul className="notice stack" style={{ listStyle: "none", marginTop: 14 }} aria-label="Avertismente">
              {c.warnings.map((w) => <li key={w}>{warningText(w)}</li>)}
            </ul>
          )}
        </div>
        <MetricTable comparison={c} />
        {general.length > 0 && <MemberTable title="Profil general" members={general} runId={c.publication.runId}
          note="Rang în sector printre eligibilii cu profil general, în ordinea scorului publicat." />}
        {priceOnly.length > 0 && <MemberTable title="Numai momentum" members={priceOnly} runId={c.publication.runId}
          note="Profil contabil nesuportat: scorul folosește doar momentumul față de tot universul de preț." />}
        <div className="panel-section">
          <p className="faint" style={{ margin: 0 }}>Rang: {c.rules.ranking}. Percentilă: {c.rules.percentile}. Mediană: {c.rules.medianPopulation}.</p>
        </div>
      </div>
    </>
  );
}

function MetricTable({ comparison }: { comparison: SectorComparison }) {
  return (
    <div className="panel-section">
      <p className="section-label">Metrici în sector · profil general</p>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th scope="col">Metrică</th>
              <th scope="col" className="num">Mediană brută</th>
              <th scope="col" className="num">Observații</th>
              <th scope="col">Normalizare</th>
            </tr>
          </thead>
          <tbody>
            {comparison.metrics.map((m) => (
              <tr key={m.metric}>
                <td>{f.metricLabel(m.metric)} <span className="faint">{f.FAMILY_LABELS[m.family ?? ""] ?? ""}</span></td>
                <td className="num">{f.ratio(m.median)}</td>
                <td className="num">{m.observations}{m.smallSample && m.observations > 0 && <span className="badge warn" style={{ marginLeft: 6 }}>mic</span>}</td>
                <td>
                  {m.normalizedInSector > 0 && <span className="badge ok">{m.normalizedInSector} în sector ({m.primaryCohortSize})</span>}{" "}
                  {m.normalizedOnFallback > 0 && <span className="badge warn">{m.normalizedOnFallback} pe fallback ({m.fallbackCohortSize})</span>}{" "}
                  {m.notNormalized > 0 && <span className="badge">{m.notNormalized} lipsă</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="faint">Valorile brute sunt raporturi fără unitate; momentum este randamentul ferestrei modelului. Mediana este informativă și nu intră în scor.</p>
    </div>
  );
}

function MemberTable({ title, members, runId, note }: { title: string; members: SectorMember[]; runId: string; note: string }) {
  return (
    <div className="panel-section">
      <p className="section-label">{title}</p>
      <p className="muted" style={{ marginTop: -6 }}>{note}</p>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th scope="col" className="num">Rang în sector</th>
              <th scope="col">Companie</th>
              <th scope="col">Stare</th>
              <th scope="col">Compozit</th>
              <th scope="col">Percentilă în sector</th>
              <th scope="col" className="num hide-mobile">Rang global</th>
            </tr>
          </thead>
          <tbody>
            {members.map((m) => (
              <tr key={m.instrumentId}>
                <td className="num">{m.sectorRank ? `${m.sectorRank} / ${m.sectorPopulation}` : f.MISSING}</td>
                <td><Link className="symbol" to={`/companies/${m.instrumentId}?runId=${runId}`}>{m.symbol}</Link>
                  <div className="faint">{f.profileLabel(m.profile)}</div></td>
                <td><EligibilityBadge eligible={m.eligible} momentumOnly={m.comparisonGroup === "PRICE_ONLY"} status={m.scoreStatus} /></td>
                <td><ZScore value={m.compositeScore} label="Compozit" /></td>
                <td><PercentileBar value={m.sectorPercentile} /></td>
                <td className="num hide-mobile">{f.count(m.globalRank)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
