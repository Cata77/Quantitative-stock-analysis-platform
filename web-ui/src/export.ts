import type { RankingQuery } from "./api/client";
import type { RankingPage, RankingRow } from "./api/types";

/** Client export (P2c): the current filters, every page of one pinned run, at most MAX_ROWS rows. */
export const MAX_ROWS = 1000;
export const PAGE_SIZE = 200;

export const COLUMNS = ["symbol", "instrumentId", "profile", "sector", "inSp500", "inNasdaq100", "eligible",
  "scoreStatus", "rank", "percentile", "compositeScore", "valueScore", "qualityScore", "momentumScore",
  "availableMetricCount", "exclusionReasons", "warnings"] as const;

function cell(value: unknown): string {
  if (value === null || value === undefined) return "";
  const text = String(value);
  // Quote separators and neutralize spreadsheet formulas.
  const safe = /^[=+\-@]/.test(text) && !/^-?\d/.test(text) ? `'${text}` : text;
  return /[",\n;]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
}

export function toCsv(rows: RankingRow[]): string {
  const lines = [COLUMNS.join(",")];
  for (const row of rows) {
    const values: Record<(typeof COLUMNS)[number], unknown> = {
      symbol: row.symbol, instrumentId: row.instrumentId, profile: row.profile, sector: row.sector,
      inSp500: row.inSp500, inNasdaq100: row.inNasdaq100, eligible: row.eligible, scoreStatus: row.scoreStatus,
      rank: row.rank, percentile: row.percentile, compositeScore: row.compositeScore, valueScore: row.valueScore,
      qualityScore: row.qualityScore, momentumScore: row.momentumScore, availableMetricCount: row.availableMetricCount,
      exclusionReasons: row.exclusions.map((e) => e.reason_code).join("|"), warnings: row.warnings.join("|"),
    };
    lines.push(COLUMNS.map((c) => cell(values[c])).join(","));
  }
  return lines.join("\r\n") + "\r\n";
}

export async function collect(fetchPage: (q: RankingQuery) => Promise<RankingPage>, filters: RankingQuery,
  runId: string): Promise<{ rows: RankingRow[]; total: number }> {
  const first = await fetchPage({ ...filters, runId, page: 0, size: PAGE_SIZE });
  if (!first.run || first.run.id !== runId) throw new Error("Publicația s-a schimbat în timpul exportului.");
  if (first.totalElements > MAX_ROWS) throw new Error(`Exportul are ${first.totalElements} rânduri; limita este ${MAX_ROWS}. Restrânge filtrele.`);
  const rows = [...first.content];
  for (let page = 1; page < first.totalPages; page++) {
    const next = await fetchPage({ ...filters, runId, page, size: PAGE_SIZE });
    if (!next.run || next.run.id !== runId || next.totalElements !== first.totalElements)
      throw new Error("Publicația s-a schimbat în timpul exportului.");
    rows.push(...next.content);
  }
  if (rows.length !== first.totalElements) throw new Error("Exportul este incomplet; încearcă din nou.");
  return { rows, total: first.totalElements };
}

export function download(name: string, csv: string): void {
  const url = URL.createObjectURL(new Blob(["﻿", csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}
