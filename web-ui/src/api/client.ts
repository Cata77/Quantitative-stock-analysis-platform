import { clearSession, readSession } from "../auth/session";
import type {
  Direction, Eligibility, FinancialSummary, Holding, HoldingInput, MonthlyPerformance, ProblemDetail, RankingPage,
  SearchPage, SectorComparison, SectorCount, Sort, TokenResponse, Universe, UserResponse,
} from "./types";

/** Error of a backend call; `kind` drives what the UI shows. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly kind: "unauthorized" | "forbidden" | "not-found" | "invalid" | "conflict" | "unavailable" | "network",
    message: string,
    readonly violations: Record<string, string> = {},
  ) {
    super(message);
  }
}

function kindOf(status: number): ApiError["kind"] {
  if (status === 401) return "unauthorized";
  if (status === 403) return "forbidden";
  if (status === 404) return "not-found";
  if (status === 409) return "conflict";
  if (status === 400 || status === 422) return "invalid";
  return "unavailable";
}

export async function request<T>(path: string, init: RequestInit & { auth?: boolean } = {}): Promise<T> {
  const { auth = true, ...options } = init;
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  headers.set("Accept", "application/json");
  if (auth) {
    const session = readSession();
    if (!session) {
      clearSession("expired");
      throw new ApiError(401, "unauthorized", "Sesiunea a expirat. Autentifică-te din nou.");
    }
    headers.set("Authorization", `Bearer ${session.token}`);
  }
  let response: Response;
  try {
    response = await fetch(path, { ...options, headers });
  } catch {
    throw new ApiError(0, "network", "Serviciul nu răspunde. Verifică dacă backend-ul rulează.");
  }
  if (response.status === 401 && auth) clearSession("expired");
  if (!response.ok) {
    let problem: Partial<ProblemDetail> = {};
    try {
      problem = await response.json();
    } catch {
      // Not every error carries a body (for example 401 from the security filter).
    }
    throw new ApiError(response.status, kindOf(response.status), problem.detail ?? defaultMessage(response.status),
      problem.violations ?? {});
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

function defaultMessage(status: number): string {
  if (status === 401) return "Sesiunea a expirat. Autentifică-te din nou.";
  if (status === 403) return "Contul nu are permisiunea necesară.";
  if (status === 404) return "Resursa nu există.";
  if (status === 503) return "Datele sunt temporar indisponibile.";
  return `Cererea a eșuat (${status}).`;
}

export interface RankingQuery {
  runId?: string;
  universe?: Universe;
  eligibility?: Eligibility;
  profile?: string;
  sector?: string;
  sort?: Sort;
  direction?: Direction;
  metric?: string;
  instrumentId?: string;
  page?: number;
  size?: number;
}

function query(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  });
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const api = {
  login: (username: string, password: string) =>
    request<TokenResponse>("/auth/login", { method: "POST", auth: false, body: JSON.stringify({ username, password }) }),
  register: (username: string, password: string) =>
    request<UserResponse>("/auth/register", { method: "POST", auth: false, body: JSON.stringify({ username, password }) }),
  rankings: (q: RankingQuery) => request<RankingPage>(`/screener/rankings${query({ ...q })}`),
  search: (text: string, page = 0, size = 10) =>
    request<SearchPage>(`/screener/search${query({ q: text, page, size })}`),
  financials: (instrumentId: string, runId: string) =>
    request<FinancialSummary>(`/screener/instruments/${encodeURIComponent(instrumentId)}/financials${query({ runId })}`),
  sectors: (runId: string) => request<SectorCount[]>(`/screener/sectors${query({ runId })}`),
  sector: (sector: string, runId: string) =>
    request<SectorComparison>(`/screener/sectors/${encodeURIComponent(sector)}/comparison${query({ runId })}`),
  performance: () => request<MonthlyPerformance>("/screener/performance/monthly"),
  holdings: () => request<Holding[]>("/portfolio"),
  createHolding: (input: HoldingInput) =>
    request<Holding>("/portfolio", { method: "POST", body: JSON.stringify(holdingBody(input)) }),
  updateHolding: (id: string, input: HoldingInput) =>
    request<Holding>(`/portfolio/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(holdingBody(input)) }),
  deleteHolding: (id: string) => request<void>(`/portfolio/${encodeURIComponent(id)}`, { method: "DELETE" }),
};

/** Decimal fields stay strings until JSON, so the user's precision is not altered client-side. */
function holdingBody(input: HoldingInput) {
  return {
    ticker: input.ticker.trim(),
    quantity: input.quantity.trim(),
    entryPrice: input.entryPrice.trim(),
    purchasedAt: new Date(input.purchasedAt).toISOString(),
  };
}
