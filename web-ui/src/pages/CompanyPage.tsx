import { Link, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { Factor, Figure, FinancialSummary, RankingRow } from "../api/types";
import { PageHeader } from "../components/Layout";
import { Amount, EligibilityBadge, PercentileBar, ZScore } from "../components/Scores";
import { Empty, ErrorState, Loading, useAsync } from "../components/States";
import * as f from "../format";

const GROUPS: { key: keyof FinancialSummary; title: string; labels: Record<string, string> }[] = [
  { key: "valuation", title: "Evaluare", labels: { marketCap: "Capitalizare", enterpriseValue: "Valoarea firmei (EV)", priceToEarnings: "P/E", priceToSales: "P/S", priceToBook: "P/B", priceToFreeCashFlow: "P/FCF", evToEbit: "EV/EBIT", freeCashFlowYield: "Randament FCF", dividendYield: "Randament dividend" } },
  { key: "profitability", title: "Profitabilitate", labels: { grossMargin: "Marjă brută", operatingMargin: "Marjă operațională", netMargin: "Marjă netă", returnOnAssets: "ROA", returnOnEquity: "ROE" } },
  { key: "financials", title: "Date financiare", labels: { revenue: "Venituri", grossProfit: "Profit brut", operatingIncome: "Profit operațional", depreciationAmortization: "Amortizare", ebitda: "EBITDA", netIncome: "Profit net", operatingCashFlow: "Flux operațional", capex: "Investiții (capex)", freeCashFlow: "Flux de numerar liber", cash: "Numerar", totalDebt: "Datorii totale", netDebt: "Datorie netă", totalAssets: "Active totale", sharesOutstanding: "Acțiuni în circulație" } },
  { key: "market", title: "Piață", labels: { price: "Preț", rsi14: "RSI 14", return1y: "Randament 1 an", momentum12m1m: "Momentum 12-1", high52w: "Maxim 52 săpt.", low52w: "Minim 52 săpt.", fromHigh52w: "Față de maxim", volatility1y: "Volatilitate 1 an", medianDollarVolume20d: "Volum median 20 zile" } },
];

export function CompanyPage() {
  const { instrumentId = "" } = useParams();
  const [params] = useSearchParams();
  const runId = params.get("runId") ?? "";
  const summary = useAsync(() => api.financials(instrumentId, runId), [instrumentId, runId]);
  const row = useAsync(() => api.rankings({ runId, instrumentId, eligibility: "ALL", size: 1 })
    .then((page) => page.content[0] ?? null), [instrumentId, runId]);

  if (!runId) return <Empty title="Lipsește publicația"><p>Deschide compania din <Link to="/rankings">clasament</Link>, ca datele să aparțină aceleiași publicații.</p></Empty>;
  if (summary.error) return <ErrorState error={summary.error} onRetry={summary.reload} />;
  if (!summary.data) return <div className="card"><Loading rows={6} /></div>;
  const data = summary.data;
  const ranking = row.data ?? null;
  const momentumOnly = ranking ? f.isMomentumOnly(ranking) : false;

  return (
    <>
      <PageHeader crumbs={[{ label: "Clasament", to: `/rankings?runId=${runId}` }, { label: data.company.symbol }]}
        title={data.company.symbol}
        chip={<EligibilityBadge eligible={data.score.eligible} momentumOnly={momentumOnly} status={data.score.status} profile={data.company.profile} />}
        actions={data.company.sector
          ? <Link className="button" to={`/sectors/${encodeURIComponent(data.company.sector)}?runId=${runId}`}>Compară în sector →</Link>
          : undefined}>
        {data.company.sector ?? "Sector necunoscut"} · {f.profileLabel(data.company.profile)}
      </PageHeader>

      <div className="split">
        <div className="panel">
          <div className="panel-head">
            <strong>Publicația din {f.date(data.company.asOfDate)}</strong>
            <span className="faint">
              {data.company.financialPeriodEnd ? `perioada financiară încheiată ${f.date(data.company.financialPeriodEnd)}` : ""}
              {f.date(data.company.filingDate) !== f.MISSING ? ` · raportare depusă ${f.date(data.company.filingDate)}` : ""}
            </span>
          </div>

          {(momentumOnly || !data.score.eligible) && (
            <div className="panel-section stack">
              {momentumOnly && (
                <p className="notice warn"><strong>Scor numai pe momentum.</strong>{" "}
                  {data.company.profile === "BANK"
                    ? <>Lipsește ancora de capital a băncii (CET1 din FR Y-9C sau cerința de capital), așa că formulele Value/Quality nu se aplică; momentumul este normalizat față de tot universul de preț.</>
                    : data.company.profile && data.company.profile !== "GENERAL"
                    ? <>Profilul contabil „{f.profileLabel(data.company.profile)}” nu este suportat de formulele Value/Quality; momentumul este normalizat față de tot universul de preț.</>
                    : <>Metricile Value și Quality nu au putut fi calculate (vezi motivele din tabelul factorilor).</>}
                  {" "}Rangul global nu se compară direct cu cel al scorurilor complete.</p>
              )}
              {!data.score.eligible && <Exclusions data={data} ranking={ranking} />}
            </div>
          )}

          <div className="panel-section">
            <p className="section-label">Scoruri pe familii</p>
            <ScoreStrip data={data} />
          </div>

          <div className="panel-section">
            <p className="section-label">Factorii modelului</p>
            {row.error ? <ErrorState error={row.error} onRetry={row.reload} /> : !row.data && row.loading ? <Loading /> : ranking
              ? <FactorTable factors={ranking.factors} weights={ranking.effectiveWeights} />
              : <p className="muted">Instrumentul nu are rânduri de factori în această publicație.</p>}
          </div>

          {GROUPS.map((group) => {
            const figures = data[group.key] as Record<string, Figure> | undefined;
            if (!figures) return null;
            return (
              <div className="panel-section" key={group.key}>
                <p className="section-label">{group.title}</p>
                <table className="plain">
                  <tbody>
                    {Object.entries(figures).map(([key, fig]) => (
                      <tr key={key}>
                        <th scope="row">{group.labels[key] ?? key}</th>
                        <td className="num">{f.figure(fig.value, fig.unit)}</td>
                        <td className="faint num">{f.isMissing(fig.value) ? f.reason(fig.reason) : f.period(fig.period)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          })}
          <div className="panel-section">
            <p className="faint" style={{ margin: 0 }}>{data.note} Definiții: {data.definitionsVersion}. Valorile în USD; perioada fiecărui indicator este afișată lângă valoare.</p>
          </div>
        </div>

        <ScoreSummary data={data} />
      </div>
    </>
  );
}

function ScoreSummary({ data }: { data: FinancialSummary }) {
  const s = data.score;
  return (
    <aside className="summary" aria-label="Rezumatul scorului">
      <div className="summary-block">
        <p className="section-label">Rezumatul scorului<span className="spacer" /><span className="note">scor z</span></p>
        <div className="summary-row"><span>Value</span><ZScore value={s.valueScore} label="Value" /></div>
        <div className="summary-row"><span>Quality</span><ZScore value={s.qualityScore} label="Quality" /></div>
        <div className="summary-row"><span>Momentum</span><ZScore value={s.momentumScore} label="Momentum" /></div>
      </div>
      <div className="summary-block">
        <div className="stat-label">Scor compozit</div>
        <Amount text={f.score(s.compositeScore)} label="Scor compozit" />
        <p className="summary-note">{s.status === "PARTIAL" ? "Din componentele disponibile" : s.status === "COMPLETE" ? "Toate componentele" : "Fără scor compozit"}</p>
      </div>
      <div className="summary-block">
        <div className="summary-row"><span>Rang</span><span>{s.rank ? `${f.count(s.rank)} / ${f.count(s.rankedInstruments)}` : f.MISSING}</span></div>
        <p className="summary-note">{s.rank ? "printre eligibilele publicației" : "fără rang: instrument exclus"}</p>
        <div className="summary-row"><span>Percentilă</span><PercentileBar value={s.percentile} /></div>
        <p className="summary-note">100 = cel mai bun scor compozit</p>
      </div>
      <div className="summary-block">
        <p className="summary-note" style={{ marginTop: 0 }}>Scorurile sunt rezultate de cercetare, nu recomandări de investiții.</p>
      </div>
    </aside>
  );
}

function ScoreStrip({ data }: { data: FinancialSummary }) {
  const s = data.score;
  return (
    <div className="kpis">
      {([["Value", s.valueScore, "pondere nominală 50%"], ["Quality", s.qualityScore, "pondere nominală 30%"], ["Momentum", s.momentumScore, "pondere nominală 20%"]] as const)
        .map(([label, value, note]) => (
          <div className="kpi" key={label}>
            <div className="kpi-label">{label}</div>
            <div className="kpi-value">{f.score(value)}</div>
            <div className="kpi-note">{f.isMissing(value) ? "lipsește, nu este zero" : note}</div>
          </div>
        ))}
    </div>
  );
}

function Exclusions({ data, ranking }: { data: FinancialSummary; ranking: RankingRow | null }) {
  const reasons = data.score.exclusionReasons ?? ranking?.exclusions.map((e) => e.reason_code) ?? [];
  return (
    <div className="notice bad" role="note">
      <strong>Instrument exclus din clasament.</strong> Datele lui rămân vizibile mai jos. Motive:
      <ul style={{ margin: "8px 0 0" }}>
        {reasons.length ? reasons.map((r) => <li key={r}>{f.reason(r)} <span className="faint mono">{r}</span></li>) : <li>nespecificate</li>}
      </ul>
    </div>
  );
}

function normalization(cohort: string | null): string {
  if (!cohort) return f.MISSING;
  if (cohort.startsWith("PRIMARY:")) return `în sector (${cohort.slice(8)})`;
  if (cohort === "PRICE_UNIVERSE") return "tot universul de preț";
  // Banks have no peer group: their own profile is the primary cohort, not a fallback.
  if (cohort === "PROFILE:BANK") return `profilul ${f.profileLabel("BANK")}`;
  if (cohort.startsWith("PROFILE:")) return `profilul ${f.profileLabel(cohort.slice(8))} (fallback)`;
  return cohort;
}

export function FactorTable({ factors, weights }: { factors: Factor[]; weights: Record<string, number> | null }) {
  const sorted = [...factors].sort((a, b) => a.family.localeCompare(b.family) || a.metric.localeCompare(b.metric));
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th scope="col">Metrică</th>
            <th scope="col">Familie</th>
            <th scope="col" className="num">Valoare brută</th>
            <th scope="col">Comparată cu</th>
            <th scope="col">Scor (z)</th>
            <th scope="col" className="num">Pondere</th>
            <th scope="col" className="num">Contribuție</th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((factor) => (
            <tr key={factor.metric}>
              <td>{f.metricLabel(factor.metric)}</td>
              <td>{f.FAMILY_LABELS[factor.family] ?? factor.family} <span className="faint">{weights ? `(${Math.round((weights[factor.family] ?? 0) * 100)}%)` : ""}</span></td>
              <td className="num">{f.ratio(factor.raw_value)}</td>
              <td>{normalization(factor.cohort)}{factor.cohort_count ? <span className="faint"> · {factor.cohort_count} companii</span> : null}
                {factor.reason && <div className="faint">{f.reason(factor.reason)}</div>}</td>
              <td><ZScore value={factor.clipped_score} label={f.metricLabel(factor.metric)} /></td>
              <td className="num">{factor.weight ? `${f.percentile(factor.weight * 100)}%` : f.MISSING}</td>
              <td className="num">{f.score(factor.contribution)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
