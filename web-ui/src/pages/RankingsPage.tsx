import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, type RankingQuery } from "../api/client";
import type { Direction, Eligibility, RankingRow, SearchItem, Sort, Universe } from "../api/types";
import { EligibilityBadge, PercentileBar, PublicationContext, ZScore } from "../components/Scores";
import { PageHeader } from "../components/Layout";
import { Empty, ErrorState, Loading, useAsync } from "../components/States";
import { collect, download, MAX_ROWS, toCsv } from "../export";
import * as f from "../format";

const SIZES = [25, 50, 100, 200];

/** Filters live in the URL, so they survive navigation, reloads and an expired session. */
export function readFilters(params: URLSearchParams): Required<Pick<RankingQuery, "universe" | "eligibility" | "sort" | "direction" | "page" | "size">> & RankingQuery {
  const pick = <T extends string>(key: string, allowed: readonly T[], fallback: T): T =>
    (allowed as readonly string[]).includes(params.get(key) ?? "") ? (params.get(key) as T) : fallback;
  const page = Number.parseInt(params.get("page") ?? "0", 10);
  const size = Number.parseInt(params.get("size") ?? "50", 10);
  return {
    runId: params.get("runId") ?? undefined,
    universe: pick<Universe>("universe", ["UNION", "SP500", "NASDAQ100"], "UNION"),
    eligibility: pick<Eligibility>("eligibility", ["ELIGIBLE", "EXCLUDED", "ALL"], "ALL"),
    profile: params.get("profile") ?? undefined,
    sector: params.get("sector") ?? undefined,
    sort: pick<Sort>("sort", ["COMPOSITE", "VALUE", "QUALITY", "MOMENTUM"], "COMPOSITE"),
    direction: pick<Direction>("direction", ["ASC", "DESC"], "DESC"),
    page: Number.isFinite(page) && page >= 0 ? page : 0,
    size: SIZES.includes(size) ? size : 50,
  };
}

export function RankingsPage() {
  const [params, setParams] = useSearchParams();
  const filters = useMemo(() => readFilters(params), [params]);
  const result = useAsync(() => api.rankings(filters), [params.toString()]);
  const run = result.data?.run ?? null;
  const sectors = useAsync(() => (run ? api.sectors(run.id) : Promise.resolve([])), [run?.id]);

  // Pin the publication of the first answer: later pages and company links stay on the same run.
  useEffect(() => {
    if (run && !filters.runId) {
      const next = new URLSearchParams(params);
      next.set("runId", run.id);
      setParams(next, { replace: true });
    }
  }, [run, filters.runId, params, setParams]);

  function update(changes: Record<string, string | undefined>, resetPage = true) {
    const next = new URLSearchParams(params);
    Object.entries(changes).forEach(([key, value]) => (value ? next.set(key, value) : next.delete(key)));
    if (resetPage) next.delete("page");
    setParams(next);
  }

  const filtersForm = run && (
    <form className="filters" aria-label="Filtre clasament" onSubmit={(e) => e.preventDefault()}>
      <div>
        <label htmlFor="eligibility">Instrumente</label>
        <select id="eligibility" value={filters.eligibility} onChange={(e) => update({ eligibility: e.target.value })}>
          <option value="ALL">Tot universul</option>
          <option value="ELIGIBLE">Numai eligibile</option>
          <option value="EXCLUDED">Numai excluse</option>
        </select>
      </div>
      <div>
        <label htmlFor="universe">Indice</label>
        <select id="universe" value={filters.universe} onChange={(e) => update({ universe: e.target.value })}>
          <option value="UNION">S&P 500 ∪ Nasdaq-100</option>
          <option value="SP500">S&P 500</option>
          <option value="NASDAQ100">Nasdaq-100</option>
        </select>
      </div>
      <div>
        <label htmlFor="sector">Sector</label>
        <select id="sector" value={filters.sector ?? ""} onChange={(e) => update({ sector: e.target.value || undefined })}>
          <option value="">Toate</option>
          {(sectors.data ?? []).map((s) => <option key={s.sector} value={s.sector}>{s.sector} ({s.members})</option>)}
        </select>
      </div>
      <div>
        <label htmlFor="profile">Profil</label>
        <select id="profile" value={filters.profile ?? ""} onChange={(e) => update({ profile: e.target.value || undefined })}>
          <option value="">Toate</option>
          {Object.keys(run.profileCoverage ?? {}).sort().map((p) => <option key={p} value={p}>{f.profileLabel(p)}</option>)}
        </select>
      </div>
      <div>
        <label htmlFor="sort">Sortare</label>
        <select id="sort" value={filters.sort} onChange={(e) => update({ sort: e.target.value })}>
          <option value="COMPOSITE">Scor compozit</option>
          <option value="VALUE">Value</option>
          <option value="QUALITY">Quality</option>
          <option value="MOMENTUM">Momentum</option>
        </select>
      </div>
      <div>
        <label htmlFor="direction">Ordine</label>
        <select id="direction" value={filters.direction} onChange={(e) => update({ direction: e.target.value })}>
          <option value="DESC">Descrescător</option>
          <option value="ASC">Crescător</option>
        </select>
      </div>
    </form>
  );

  return (
    <>
      <PageHeader crumbs={[{ label: "Analiză" }, { label: "Clasament" }]} title="Clasament publicat"
        chip={run ? <span className="chip">Model {run.modelVersion}</span> : undefined}
        actions={result.data && run ? <ExportButton filters={filters} runId={run.id} total={result.data.totalElements} /> : undefined}>
        Companii comparate pe Value, Quality și Momentum. Fiecare scor vine dintr-o publicație imuabilă; un scor absent nu este zero.
      </PageHeader>

      {result.error ? <ErrorState error={result.error} onRetry={result.reload} /> : null}
      {!result.error && !result.data && <div className="card"><Loading /></div>}
      {result.data && !run && (
        <>
          <div className="card"><CompanySearch /></div>
          <div className="section"><Empty title="Nu există încă o publicație completă">
            <p>Clasamentul apare după prima publicare a scorurilor (Research Engine).</p>
          </Empty></div>
        </>
      )}

      {result.data && run && (
        <div className="split">
          <div className="panel">
            <div className="panel-section"><CompanySearch runId={run.id} /></div>
            <div className="panel-section">
              <p className="section-label">Filtre</p>
              {filtersForm}
            </div>
            <div className="panel-section" style={{ paddingBottom: 12 }}>
              <p className="section-label" style={{ marginBottom: 0 }}>Rezultate<span className="spacer" />
                <span className="note">{f.count(result.data.totalElements)} instrumente</span></p>
            </div>
            <Results rows={result.data.content} loading={result.loading} runId={run.id} />
            <div className="pagination">
              <span className="muted">pagina {result.data.totalElements ? filters.page + 1 : 0} din {result.data.totalPages}</span>
              <span className="spacer" />
              <label htmlFor="size" className="sr-only">Rânduri pe pagină</label>
              <select id="size" style={{ width: "auto" }} value={filters.size} onChange={(e) => update({ size: e.target.value })}>
                {SIZES.map((s) => <option key={s} value={s}>{s} / pagină</option>)}
              </select>
              <button className="button small" disabled={filters.page === 0} onClick={() => update({ page: String(filters.page - 1) }, false)}>← Înapoi</button>
              <button className="button small" disabled={filters.page + 1 >= result.data.totalPages}
                onClick={() => update({ page: String(filters.page + 1) }, false)}>Înainte →</button>
            </div>
          </div>
          <aside className="summary" aria-label="Rezumatul publicației">
            <PublicationContext run={run} freshness={result.data.freshness} ageDays={result.data.ageDays}
              maximumAgeDays={result.data.maximumAgeDays} />
            <div className="summary-block">
              <p className="section-label">Cum se citește rangul</p>
              <p className="muted" style={{ margin: 0, fontSize: 13 }}>
                Rangul și percentila compară toate cele {f.count(run.scoredCount)} instrumente eligibile ale publicației
                (reuniunea S&P 500 și Nasdaq-100). Filtrele clasamentului <strong>nu</strong> le recalculează.
              </p>
              <p className="muted" style={{ marginBottom: 0, fontSize: 13 }}>
                <span className="badge accent">Numai momentum</span> marchează scorurile calculate doar din
                momentum: profiluri contabile nesuportate (bănci, asigurători, REIT, profil neverificat) sau companii
                fără date Value și Quality. Rangul lor global nu este comparabil cu al scorurilor complete.
              </p>
              <Link className="button block" style={{ marginTop: 14 }} to={`/sectors?runId=${run.id}`}>Compară pe sectoare</Link>
            </div>
          </aside>
        </div>
      )}
    </>
  );
}

function Results({ rows, loading, runId }: { rows: RankingRow[]; loading: boolean; runId: string }) {
  if (!rows.length) return <div className="panel-section"><Empty title="Niciun rezultat pentru filtrele alese"><p>Schimbă filtrele sau alege tot universul.</p></Empty></div>;
  return (
    <div className="table-wrap" aria-busy={loading}>
      <table>
        <caption className="sr-only">Clasamentul publicației {runId}</caption>
        <thead>
          <tr>
            <th scope="col" className="num">Rang</th>
            <th scope="col">Companie</th>
            <th scope="col" className="hide-mobile">Sector</th>
            <th scope="col">Stare</th>
            <th scope="col">Compozit</th>
            <th scope="col" className="hide-mobile num">Value</th>
            <th scope="col" className="hide-mobile num">Quality</th>
            <th scope="col" className="hide-mobile num">Momentum</th>
            <th scope="col">Percentilă</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const momentumOnly = f.isMomentumOnly(row);
            return (
              <tr key={row.instrumentId}>
                <td className="num">{f.count(row.rank)}</td>
                <td className="company">
                  <Link className="symbol" to={`/companies/${row.instrumentId}?runId=${runId}`}>{row.symbol}</Link>
                  <div className="faint">{f.profileLabel(row.profile)}{row.inSp500 ? " · S&P 500" : ""}{row.inNasdaq100 ? " · Nasdaq-100" : ""}</div>
                </td>
                <td className="hide-mobile">{row.sector ?? f.MISSING}</td>
                <td>
                  <EligibilityBadge eligible={row.eligible} momentumOnly={momentumOnly} status={row.scoreStatus} profile={row.profile} />
                  {!row.eligible && row.exclusions[0] && <div className="faint">{f.reason(row.exclusions[0].reason_code)}</div>}
                </td>
                <td><ZScore value={row.compositeScore} label="Compozit" /></td>
                <td className="hide-mobile num"><ZScore value={row.valueScore} label="Value" compact /></td>
                <td className="hide-mobile num"><ZScore value={row.qualityScore} label="Quality" compact /></td>
                <td className="hide-mobile num"><ZScore value={row.momentumScore} label="Momentum" compact /></td>
                <td><PercentileBar value={row.percentile} /></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function ExportButton({ filters, runId, total }: { filters: RankingQuery; runId: string; total: number }) {
  const [state, setState] = useState<{ busy: boolean; error?: string }>({ busy: false });
  const tooMany = total > MAX_ROWS;
  async function run() {
    setState({ busy: true });
    try {
      const { rows } = await collect(api.rankings, { ...filters, page: undefined, size: undefined }, runId);
      download(`clasament-${runId.slice(0, 8)}.csv`, toCsv(rows));
      setState({ busy: false });
    } catch (e) {
      setState({ busy: false, error: e instanceof Error ? e.message : "Exportul a eșuat." });
    }
  }
  return (
    <>
      <button className="button primary" onClick={run} disabled={state.busy || tooMany || total === 0}
        title={tooMany ? `Limita exportului este ${MAX_ROWS} rânduri` : "Toate paginile filtrului curent, din aceeași publicație"}>
        {state.busy ? "Se exportă…" : `Export CSV (${f.count(total)})`}
      </button>
      {state.error && <span className="field-error" role="alert">{state.error}</span>}
    </>
  );
}

function CompanySearch({ runId }: { runId?: string }) {
  const [text, setText] = useState("");
  const [items, setItems] = useState<SearchItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const value = text.trim();
    if (value.length < 2) { setItems(null); setError(null); return; }
    let current = true;
    const timer = window.setTimeout(() => {
      api.search(value, 0, 8).then((page) => current && setItems(page.content),
        (e) => current && setError(e instanceof Error ? e.message : "Căutarea a eșuat."));
    }, 250);
    return () => { current = false; window.clearTimeout(timer); };
  }, [text]);
  return (
    <div role="search">
      <label htmlFor="company-search">Caută o companie (simbol, nume sau sector)</label>
      <input id="company-search" type="search" value={text} placeholder="ex. AAPL, Apple, bank of"
        onChange={(e) => setText(e.target.value)} maxLength={100} autoComplete="off" />
      {error && <p className="field-error" role="alert">{error}</p>}
      {items && (
        <ul aria-live="polite" className="search-results">
          {items.length === 0 && <li className="muted">Niciun rezultat.</li>}
          {items.map((item) => {
            const target = runId ?? item.score?.runId;
            return (
              <li key={item.instrumentId} className="row">
                {target ? <Link className="symbol" to={`/companies/${item.instrumentId}?runId=${target}`}>{item.symbol}</Link>
                  : <span className="symbol">{item.symbol}</span>}
                <span>{item.name}</span>
                <span className="faint">{item.sector ?? ""}</span>
                <span className="spacer" />
                <span className="faint">{item.score?.rank ? `rang ${item.score.rank}` : item.score ? "exclus" : "fără scor"}</span>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
