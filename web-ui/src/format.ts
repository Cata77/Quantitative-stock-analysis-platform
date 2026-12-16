// Display helpers. null/undefined renders as "—" (missing), never as 0.

export const MISSING = "—";

const number2 = new Intl.NumberFormat("ro-RO", { maximumFractionDigits: 2, minimumFractionDigits: 2 });
const number3 = new Intl.NumberFormat("ro-RO", { maximumFractionDigits: 3, minimumFractionDigits: 3 });
const compact = new Intl.NumberFormat("ro-RO", { notation: "compact", maximumFractionDigits: 2 });
const integer = new Intl.NumberFormat("ro-RO", { maximumFractionDigits: 0 });

export const isMissing = (value: unknown): value is null | undefined => value === null || value === undefined;

export function score(value: number | null | undefined): string {
  return isMissing(value) ? MISSING : number3.format(value);
}

export function percentile(value: number | null | undefined): string {
  return isMissing(value) ? MISSING : `${number2.format(value)}`;
}

export function count(value: number | null | undefined): string {
  return isMissing(value) ? MISSING : integer.format(value);
}

export function ratio(value: number | null | undefined): string {
  return isMissing(value) ? MISSING : number3.format(value);
}

/** Figure of the financial summary in its unit (USD, shares, MULTIPLE, PERCENT, INDEX). */
export function figure(value: number | undefined, unit: string): string {
  if (isMissing(value)) return MISSING;
  switch (unit) {
    case "USD": return Math.abs(value) >= 1e5 ? `${compact.format(value)} USD` : `${number2.format(value)} USD`;
    case "shares": return `${compact.format(value)} acțiuni`;
    case "MULTIPLE": return `${number2.format(value)}×`;
    case "PERCENT": return `${number2.format(value)}%`;
    case "INDEX": return number2.format(value);
    default: return `${number2.format(value)} ${unit}`;
  }
}

/** Return given as a fraction, shown as a signed percentage: 0.0677 -> "+6,77%". */
export function returnPct(value: number | null | undefined): string {
  if (isMissing(value)) return MISSING;
  const text = number2.format(Math.abs(value * 100));
  return `${value < 0 ? "−" : value > 0 ? "+" : ""}${text}%`;
}

export function date(value: string | null | undefined): string {
  if (!value) return MISSING;
  const parsed = new Date(value.length === 10 ? `${value}T00:00:00Z` : value);
  if (Number.isNaN(parsed.getTime()) || parsed.getUTCFullYear() < 1950) return MISSING;
  return parsed.toLocaleDateString("ro-RO", { year: "numeric", month: "long", day: "numeric", timeZone: "UTC" });
}

export function dateTime(value: string | null | undefined): string {
  if (!value) return MISSING;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return MISSING;
  return parsed.toLocaleString("ro-RO", { dateStyle: "medium", timeStyle: "short" });
}

export const METRIC_LABELS: Record<string, string> = {
  book_market: "Book / market",
  ebit_ev: "EBIT / EV",
  fcf_yield: "Randament FCF",
  cash_earnings: "Calitatea numerarului",
  gross_profitability: "Profit brut / active",
  roic: "ROIC",
  momentum: "Momentum 12-1",
  earnings_yield: "Randamentul profitului",
  tangible_book: "Capital tangibil / market",
  net_payout: "Distribuire netă / market",
  roa: "ROA",
  cet1: "Rata CET1",
  credit_quality: "Calitatea creditelor",
};

export const FAMILY_LABELS: Record<string, string> = { value: "Value", quality: "Quality", momentum: "Momentum" };

export const PROFILE_LABELS: Record<string, string> = {
  GENERAL: "General",
  BANK: "Bancă",
  FINANCIAL: "Financiar",
  INSURER: "Asigurări",
  EQUITY_REIT: "REIT",
  UNKNOWN: "Profil neverificat",
};

const REASONS: Record<string, string> = {
  NOT_REPORTED: "nu este raportat",
  NO_SELECTED_CANONICAL_FACT: "nicio valoare raportată selectabilă",
  INSUFFICIENT_PRICE_HISTORY: "istoric de preț insuficient",
  STALE_FILING: "raportare prea veche",
  STALE_SHARES: "număr de acțiuni vechi",
  INVALID_DENOMINATOR: "numitor invalid (capital propriu ≤ 0)",
  NO_COMPATIBLE_COHORT: "prea puține companii comparabile",
  INSUFFICIENT_HISTORY: "istoric de preț insuficient",
  NO_DISPERSION: "fără dispersie în cohortă",
  FAILED_QUALITY_CHECK: "nu trece verificarea de calitate",
  NO_VALID_NORMALIZED_METRICS: "nicio metrică normalizabilă",
  MODEL_NOT_SUPPORTED: "profil contabil nesuportat de model",
  MISSING_SECTOR: "fără sector",
  MISSING_SCORE_DATE_PRICE: "fără preț la data scorului",
  INACTIVE_OR_UNSUPPORTED_SECURITY: "titlu inactiv sau nesuportat",
  INCOMPLETE_LIQUIDITY_WINDOW: "fereastră de lichiditate incompletă",
  NON_PRIMARY_SHARE_CLASS: "clasă de acțiuni secundară",
};

/** Human wording for a reason code ("FIELD:CODE" or "CODE:detail"); unknown codes stay verbatim. */
export function reason(code: string | null | undefined): string {
  if (!code) return "";
  const parts = code.split(":");
  const at = parts.findIndex((p) => REASONS[p]);
  if (at < 0) {
    if (parts[0] === "MISSING_INPUT") return `lipsește componenta ${parts.slice(1).join(":")}`;
    return code;
  }
  const text = REASONS[parts[at]];
  const context = [...parts.slice(0, at), ...parts.slice(at + 1)].join(":");
  return context ? `${text} (${context})` : text;
}

/** Periods of display indicators come from the API in English; render them in Romanian. */
export function period(value: string | undefined): string {
  if (!value) return "";
  return value.replace(/^TTM to (\d{4}-\d{2}-\d{2})$/, (_, d) => `12 luni până la ${date(d)}`)
    .replace(/^(\d+) sessions to (\d{4}-\d{2}-\d{2})$/, (_, n, d) => `${n} ședințe până la ${date(d)}`)
    .replace(/^(\d{4}-\d{2}-\d{2})$/, (_, d) => date(d));
}

export function metricLabel(metric: string): string {
  return METRIC_LABELS[metric] ?? metric;
}

export function profileLabel(profile: string | null | undefined): string {
  return profile ? (PROFILE_LABELS[profile] ?? profile) : MISSING;
}

/** Profiles with Value/Quality formulas: GENERAL, and BANK from model 1.6.0 (FR Y-9C capital). */
export const SCORED_PROFILES = new Set(["GENERAL", "BANK"]);

/** A row scored on momentum only (unsupported accounting profile): its rank compares a different score. */
export function isMomentumOnly(row: { profile: string; eligible: boolean; effectiveWeights?: Record<string, number> | null }): boolean {
  if (!row.eligible) return false;
  if (!SCORED_PROFILES.has(row.profile)) return true;
  const w = row.effectiveWeights;
  return !!w && w.momentum === 1 && !w.value && !w.quality;
}

export function modelStatus(status: string | undefined): string {
  switch (status) {
    case "FROZEN_RESEARCH_HYPOTHESIS": return "ipoteză de cercetare; testul pe istoric nu a arătat putere predictivă";
    default: return status ?? MISSING;
  }
}

export function publicationType(type: string | undefined): string {
  switch (type) {
    case "CURRENT_RESEARCH_SNAPSHOT": return "instantaneu curent de cercetare";
    case "MONTH_END_RESEARCH": return "publicație de sfârșit de lună";
    default: return type ?? MISSING;
  }
}
