// Contracts of the web backend (Documentation/ENDPOINTS.md). Numbers may be null: a missing
// score or metric is never zero.

export type Universe = "UNION" | "SP500" | "NASDAQ100";
export type Eligibility = "ELIGIBLE" | "EXCLUDED" | "ALL";
export type Sort = "COMPOSITE" | "VALUE" | "QUALITY" | "MOMENTUM" | "CONTRIBUTION";
export type Direction = "ASC" | "DESC";

export interface TokenResponse {
  accessToken: string;
  tokenType: string;
  expiresAt: string;
}

export interface UserResponse {
  id: string;
  username: string;
  createdAt: string;
}

export interface ProfileCounts {
  expected: number;
  scored: number;
  excluded: number;
}

export interface Run {
  id: string;
  asOfDate: string;
  marketCutoff: string;
  knowledgeCutoff: string;
  publishedAt: string;
  modelVersion: string;
  modelStatus: string;
  publicationType: string;
  timingPolicy: string;
  expectedCount: number;
  scoredCount: number;
  excludedCount: number;
  coverage: number;
  complete: boolean;
  classificationVersionId?: string;
  profileCoverage?: Record<string, ProfileCounts>;
}

export interface Factor {
  metric: string;
  family: "value" | "quality" | "momentum";
  raw_value: number | null;
  cohort: string | null;
  cohort_count: number;
  clipped_score: number | null;
  weight: number;
  contribution: number | null;
  reason: string | null;
}

export interface Exclusion {
  stage: string;
  reason_code: string;
  affected_metric: string | null;
  detail: string | null;
}

export interface RankingRow {
  instrumentId: string;
  issuerId: string;
  symbol: string;
  rank: number | null;
  percentile: number | null;
  compositeScore: number | null;
  valueScore: number | null;
  qualityScore: number | null;
  momentumScore: number | null;
  valueContribution: number | null;
  qualityContribution: number | null;
  momentumContribution: number | null;
  eligible: boolean;
  scoreStatus: string | null;
  scoreCoverage: { expected_metrics: number; normalized_metrics: number; available_families: number } | null;
  effectiveWeights: Record<string, number> | null;
  profile: string;
  sector: string | null;
  peerGroup: string | null;
  inSp500: boolean;
  inNasdaq100: boolean;
  availableMetricCount: number;
  missingMetricCount: number;
  warnings: string[];
  factors: Factor[];
  exclusions: Exclusion[];
}

export interface RankingPage {
  requestedAsOf: string;
  run: Run | null;
  freshness: "CURRENT" | "STALE" | "UNAVAILABLE";
  ageDays: number | null;
  maximumAgeDays: number;
  page: number;
  size: number;
  totalElements: number;
  totalPages: number;
  content: RankingRow[];
}

export interface SearchItem {
  instrumentId: string;
  symbol: string;
  name: string;
  exchange: string | null;
  sector: string | null;
  score: { runId?: string; rank?: number | null; eligible?: boolean; percentile?: number | null } | null;
  relevance: number;
}

export interface SearchPage {
  query: string;
  page: number;
  size: number;
  totalElements: number;
  totalPages: number;
  content: SearchItem[];
}

/** unit: USD, shares, MULTIPLE, PERCENT or INDEX. A missing value carries only its reason. */
export interface Figure {
  value?: number;
  unit: string;
  period?: string;
  reason?: string;
}

export interface FinancialSummary {
  company: {
    instrumentId: string;
    symbol: string;
    sector?: string;
    profile?: string;
    runId: string;
    asOfDate: string;
    financialPeriodEnd?: string;
    filingDate?: string;
  };
  valuation?: Record<string, Figure>;
  profitability?: Record<string, Figure>;
  financials?: Record<string, Figure>;
  market?: Record<string, Figure>;
  score: {
    eligible: boolean;
    status?: string;
    rank?: number;
    rankedInstruments?: number;
    percentile?: number;
    compositeScore?: number;
    valueScore?: number;
    qualityScore?: number;
    momentumScore?: number;
    exclusionReasons?: string[];
    missingMetrics?: Record<string, string>;
  };
  definitionsVersion: string;
  note: string;
}

export interface SectorCount {
  sector: string;
  members: number;
  eligible: number;
  general: number;
}

export interface SectorMetric {
  metric: string;
  family: string | null;
  observations: number;
  median: number | null;
  normalizedInSector: number;
  normalizedOnFallback: number;
  notNormalized: number;
  primaryCohortSize: number | null;
  fallbackCohort: string | null;
  fallbackCohortSize: number | null;
  smallSample: boolean;
}

export interface SectorMember {
  instrumentId: string;
  symbol: string;
  profile: string;
  comparisonGroup: "GENERAL" | "PRICE_ONLY";
  eligible: boolean;
  scoreStatus: string | null;
  compositeScore: number | null;
  globalRank: number | null;
  globalPercentile: number | null;
  sectorRank: number | null;
  sectorPercentile: number | null;
  sectorPopulation: number | null;
  metrics: { metric: string; family: string; raw: number | null; normalization: string; cohort: string | null; cohortCount: number; reason: string | null }[];
}

export interface SectorComparison {
  publication: { runId: string; asOfDate: string; modelVersion: string; classificationVersionId: string | null };
  sector: string;
  population: { members: number; eligible: number; profiles: Record<string, number>; peerGroupMembers: number };
  groups: { group: string; definition: string; members: number; eligible: number; smallSample: boolean }[];
  metrics: SectorMetric[];
  members: SectorMember[];
  warnings: string[];
  rules: { sectorSource: string; ranking: string; percentile: string; smallSampleBelow: number; medianPopulation: string };
}

export interface Holding {
  id: string;
  ticker: string;
  quantity: number;
  entryPrice: number;
  purchasedAt: string;
}

export interface HoldingInput {
  ticker: string;
  quantity: string;
  entryPrice: string;
  purchasedAt: string;
}

export interface ProblemDetail {
  status: number;
  title?: string;
  detail?: string;
  violations?: Record<string, string>;
}

/** GET /screener/performance/monthly. Returns are fractions (0.0123 = 1,23%), gross of costs. */
export type PerformanceStatus = "COMPLETE" | "PARTIAL" | "NOT_STARTED";

export interface PerformanceMonth {
  runId: string;
  scoreDate: string;
  modelVersion: string;
  knowledgeCutoff: string | null;
  entrySession: string | null;
  exitSession: string | null;
  evaluatedExit: string | null;
  status: PerformanceStatus;
  vintage: string | null;
  ranked: number | null;
  withoutPrices: number | null;
  instruments: number | null;
  groupSize: number | null;
  allReturn: number | null;
  topReturn: number | null;
  bottomReturn: number | null;
  rankIc: number | null;
  cumulativeAll: number | null;
  cumulativeTop: number | null;
  cumulativeBottom: number | null;
}

export interface MonthlyPerformance {
  months: PerformanceMonth[];
  summary: {
    completeMonths: number;
    monthsTopBeatAll: number;
    cumulativeAll: number | null;
    cumulativeTop: number | null;
    cumulativeBottom: number | null;
  };
}
