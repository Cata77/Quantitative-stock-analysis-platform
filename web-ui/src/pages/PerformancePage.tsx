import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { PerformanceMonth, PerformanceStatus } from "../api/types";
import { PageHeader } from "../components/Layout";
import { Empty, ErrorState, Loading, useAsync } from "../components/States";
import * as f from "../format";

const STATUS: Record<PerformanceStatus, { label: string; badge: string }> = {
  COMPLETE: { label: "Completă", badge: "ok" },
  PARTIAL: { label: "În desfășurare", badge: "warn" },
  NOT_STARTED: { label: "Neînceput", badge: "" },
};

const SERIES = [
  { key: "cumulativeTop", label: "Primele 20%", className: "perf-top" },
  { key: "cumulativeAll", label: "Toate clasate", className: "perf-all" },
  { key: "cumulativeBottom", label: "Ultimele 20%", className: "perf-bottom" },
] as const;

type SeriesKey = (typeof SERIES)[number]["key"];

function monthLabel(value: string | null): string {
  if (!value) return f.MISSING;
  return new Date(`${value}T00:00:00Z`).toLocaleDateString("ro-RO", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}


export function PerformancePage() {
  const result = useAsync(() => api.performance(), []);
  if (result.error) return <ErrorState error={result.error} onRetry={result.reload} />;
  if (!result.data) return <div className="card"><Loading rows={6} /></div>;
  const { months, summary } = result.data;
  if (months.length === 0) return <Empty title="Nu există încă publicații de sfârșit de lună" />;
  const complete = months.filter((m) => m.status === "COMPLETE" && m.topReturn !== null);
  return (
    <>
      <PageHeader crumbs={[{ label: "Analiză" }, { label: "Randament" }]} title="Randamentul publicațiilor lunare">
        Cât au câștigat, în luna de după publicare, acțiunile pe care modelul le-a pus sus față de cele puse jos
        și față de media tuturor acțiunilor clasate.
      </PageHeader>
      <div className="callout" role="note">
        <strong>O observație, nu o dovadă.</strong> Câteva luni nu arată dacă modelul funcționează: rezultatele unei
        singure luni pot fi noroc, iar o concluzie cere de regulă câțiva ani de luni. Randamentele sunt brute (fără
        costuri de tranzacționare), din prețuri ajustate pentru splituri și dividende. Versiunea modelului poate
        diferi de la o lună la alta. Nici testul pe istoric (2017–2022) nu a arătat că scorul anticipează
        randamentul: vezi <Link to="/about">ce înseamnă un scor</Link>.
      </div>
      <div className="panel">
        <div className="panel-section">
          <p className="section-label">Cumulat pe {summary.completeMonths} {summary.completeMonths === 1 ? "lună completă" : "luni complete"}</p>
          <div className="kpis">
            <div className="kpi"><div className="kpi-label">Primele 20%</div>
              <div className="kpi-value">{f.returnPct(summary.cumulativeTop)}</div>
              <div className="kpi-note">după rangul publicat</div></div>
            <div className="kpi"><div className="kpi-label">Toate clasate</div>
              <div className="kpi-value">{f.returnPct(summary.cumulativeAll)}</div>
              <div className="kpi-note">egal ponderate</div></div>
            <div className="kpi"><div className="kpi-label">Ultimele 20%</div>
              <div className="kpi-value">{f.returnPct(summary.cumulativeBottom)}</div>
              <div className="kpi-note">după rangul publicat</div></div>
            <div className="kpi"><div className="kpi-label">Luni în care primele 20% au bătut media</div>
              <div className="kpi-value">{summary.monthsTopBeatAll} din {summary.completeMonths}</div>
              <div className="kpi-note">luni complete</div></div>
          </div>
        </div>
        {complete.length > 0 && (
          <div className="panel-section">
            <p className="section-label">Evoluția cumulată</p>
            <CumulativeChart months={complete} />
          </div>
        )}
      </div>
      <div className="table-wrap">
        <table>
          <caption className="sr-only">Randamentul fiecărei publicații de sfârșit de lună</caption>
          <thead>
            <tr>
              <th scope="col">Publicația</th>
              <th scope="col">Model</th>
              <th scope="col">Perioada</th>
              <th scope="col">Stare</th>
              <th scope="col" className="num">Primele 20%</th>
              <th scope="col" className="num">Toate</th>
              <th scope="col" className="num">Ultimele 20%</th>
              <th scope="col" className="num">Primele − toate</th>
              <th scope="col" className="num">IC de rang</th>
              <th scope="col" className="num">Acțiuni</th>
            </tr>
          </thead>
          <tbody>
            {months.map((m) => <MonthRow key={m.runId} month={m} />)}
          </tbody>
        </table>
      </div>
      <p className="faint" style={{ marginTop: 12 }}>
        Perioada începe la închiderea primei sesiuni de după publicare (când clasamentul putea fi folosit) și se termină
        la ultima sesiune a lunii următoare. O lună în desfășurare este evaluată până la ultima sesiune colectată și nu
        intră în cumulat. Acțiunile fără preț la intrare sau la ieșire (de exemplu delistate) sunt scoase din calcul.
        IC de rang: corelația dintre rangul publicat și randament (pozitiv = clasamentul a sortat corect).
      </p>
    </>
  );
}

function MonthRow({ month: m }: { month: PerformanceMonth }) {
  const status = STATUS[m.status];
  const spread = m.topReturn !== null && m.allReturn !== null ? m.topReturn - m.allReturn : null;
  return (
    <tr>
      <td><Link to={`/rankings?runId=${m.runId}`}>{f.date(m.scoreDate)}</Link></td>
      <td>{m.modelVersion}</td>
      <td>{m.entrySession ? `${f.date(m.entrySession)} → ${f.date(m.evaluatedExit ?? m.exitSession)}` : f.MISSING}</td>
      <td><span className={`badge ${status.badge}`}>{status.label}</span></td>
      <td className="num">{f.returnPct(m.topReturn)}</td>
      <td className="num">{f.returnPct(m.allReturn)}</td>
      <td className="num">{f.returnPct(m.bottomReturn)}</td>
      <td className="num">{f.returnPct(spread)}</td>
      <td className="num">{f.score(m.rankIc)}</td>
      <td className="num" title={m.withoutPrices ? `${m.withoutPrices} fără prețuri` : undefined}>
        {f.count(m.instruments)}{m.withoutPrices ? <span className="faint"> / {f.count(m.ranked)}</span> : null}
      </td>
    </tr>
  );
}

const WIDTH = 640;
const HEIGHT = 240;
const PAD = { top: 16, right: 104, bottom: 28, left: 48 };

/** Step of 1, 2 or 5 × 10^k that gives about four gridlines. */
function niceStep(span: number): number {
  const raw = span / 4;
  const power = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 5, 10].map((m) => m * power).find((s) => s >= raw) ?? raw;
}

/** Cumulative growth of the three groups; the first point is the start (0%) of the first month. */
export function CumulativeChart({ months }: { months: PerformanceMonth[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const labels = [monthLabel(months[0].entrySession), ...months.map((m) => monthLabel(m.evaluatedExit))];
  const values = (key: SeriesKey) => [0, ...months.map((m) => m[key] ?? 0)];
  const all = SERIES.flatMap((s) => values(s.key));
  const step = niceStep(Math.max(Math.max(...all) - Math.min(...all), 0.01));
  const low = Math.floor(Math.min(0, ...all) / step) * step;
  const high = Math.ceil(Math.max(0, ...all) / step) * step;
  const plotW = WIDTH - PAD.left - PAD.right;
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const x = (i: number) => PAD.left + (labels.length === 1 ? 0 : (i * plotW) / (labels.length - 1));
  const y = (v: number) => PAD.top + ((high - v) / (high - low)) * plotH;
  const ticks: number[] = [];
  for (let t = low; t <= high + step / 2; t += step) ticks.push(Number(t.toFixed(10)));
  const last = labels.length - 1;
  // End labels, pushed apart so they never overlap.
  const ends = SERIES.map((s) => ({ ...s, value: values(s.key)[last], y: y(values(s.key)[last]) }))
    .sort((a, b) => a.y - b.y);
  for (let i = 1; i < ends.length; i += 1) ends[i].y = Math.max(ends[i].y, ends[i - 1].y + 15);
  const column = plotW / Math.max(1, labels.length - 1);
  return (
    <figure className="perf-chart">
      <div className="perf-legend" aria-hidden="true">
        {SERIES.map((s) => <span key={s.key}><i className={s.className} />{s.label}</span>)}
      </div>
      <div className="perf-plot">
        <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img"
          aria-label={`Randament cumulat: ${SERIES.map((s) => `${s.label} ${f.returnPct(values(s.key)[last])}`).join(", ")}`}
          onMouseLeave={() => setHover(null)}>
          {ticks.map((t) => (
            <g key={t}>
              <line className={t === 0 ? "perf-zero" : "perf-grid"} x1={PAD.left} x2={WIDTH - PAD.right} y1={y(t)} y2={y(t)} />
              <text className="perf-axis" x={PAD.left - 8} y={y(t) + 4} textAnchor="end">{f.returnPct(t)}</text>
            </g>
          ))}
          {labels.map((label, i) => (
            <text key={i} className="perf-axis" x={x(i)} y={HEIGHT - 8} textAnchor="middle">{label}</text>
          ))}
          {hover !== null && <line className="perf-cross" x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + plotH} />}
          {SERIES.map((s) => {
            const v = values(s.key);
            return (
              <g key={s.key} className={s.className}>
                <polyline fill="none" points={v.map((value, i) => `${x(i)},${y(value)}`).join(" ")} />
                {v.map((value, i) => <circle key={i} cx={x(i)} cy={y(value)} r={hover === i ? 5 : 4} />)}
              </g>
            );
          })}
          {ends.map((e) => (
            <text key={e.key} className="perf-end" x={x(last) + 10} y={e.y + 4}>{e.label} {f.returnPct(e.value)}</text>
          ))}
          {labels.map((_, i) => (
            <rect key={i} x={x(i) - column / 2} y={PAD.top} width={column} height={plotH} fill="transparent"
              onMouseEnter={() => setHover(i)} />
          ))}
        </svg>
        {hover !== null && (
          <div className="perf-tooltip" role="status"
            style={{ left: `${(x(hover) / WIDTH) * 100}%`, transform: hover > last / 2 ? "translateX(calc(-100% - 12px))" : "translateX(12px)" }}>
            <strong>{hover === 0 ? `Start, ${labels[0]}` : labels[hover]}</strong>
            {SERIES.map((s) => (
              <span key={s.key}><i className={s.className} />{s.label}<b>{f.returnPct(values(s.key)[hover])}</b></span>
            ))}
          </div>
        )}
      </div>
    </figure>
  );
}
