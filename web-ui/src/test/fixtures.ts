import type { RankingPage, RankingRow, Run } from "../api/types";

export const RUN_ID = "bead056b-eb58-4e18-aa5b-6e7815d6f8e9";

export const run: Run = {
  id: RUN_ID, asOfDate: "2026-10-30", marketCutoff: "2026-10-30T20:00:00Z", knowledgeCutoff: "2026-11-01T20:00:00Z",
  publishedAt: "2026-11-02T11:11:04Z", modelVersion: "1.5.0", modelStatus: "FROZEN_RESEARCH_HYPOTHESIS",
  publicationType: "CURRENT_RESEARCH_SNAPSHOT", timingPolicy: "CURRENT_SNAPSHOT_V1", expectedCount: 518,
  scoredCount: 515, excludedCount: 3, coverage: 0.994, complete: true,
  profileCoverage: { GENERAL: { expected: 411, scored: 408, excluded: 3 }, FINANCIAL: { expected: 49, scored: 49, excluded: 0 } },
};

export function row(overrides: Partial<RankingRow> = {}): RankingRow {
  return {
    instrumentId: "11111111-1111-1111-1111-111111111111", issuerId: "i", symbol: "AAPL", rank: 253, percentile: 50.97,
    compositeScore: 0.01, valueScore: -0.25, qualityScore: 0.4, momentumScore: 0.1, valueContribution: null,
    qualityContribution: null, momentumContribution: null, eligible: true, scoreStatus: "PARTIAL",
    scoreCoverage: { expected_metrics: 7, normalized_metrics: 5, available_families: 3 },
    effectiveWeights: { value: 0.5, quality: 0.3, momentum: 0.2 }, profile: "GENERAL", sector: "Information Technology",
    peerGroup: "Information Technology", inSp500: true, inNasdaq100: true, availableMetricCount: 5, missingMetricCount: 2,
    warnings: [], factors: [], exclusions: [], ...overrides,
  };
}

export function page(content: RankingRow[], overrides: Partial<RankingPage> = {}): RankingPage {
  return {
    requestedAsOf: "2026-11-06", run, freshness: "CURRENT", ageDays: 7, maximumAgeDays: 35, page: 0, size: 50,
    totalElements: content.length, totalPages: content.length ? 1 : 0, content, ...overrides,
  };
}

export function json(body: unknown, status = 200): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

export function login(username = "alice", minutes = 15): void {
  sessionStorage.setItem("quant.session.v1", JSON.stringify({
    token: "test-token", username, expiresAt: new Date(Date.now() + minutes * 60_000).toISOString(),
  }));
}
