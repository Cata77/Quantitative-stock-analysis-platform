import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import { onSessionChange, readSession, saveSession } from "../auth/session";
import { collect, MAX_ROWS, toCsv } from "../export";
import * as f from "../format";
import { validateHolding } from "../pages/PortfolioPage";
import { readFilters } from "../pages/RankingsPage";
import { json, login, page, row, RUN_ID } from "./fixtures";

afterEach(() => vi.restoreAllMocks());

describe("session", () => {
  it("expires at expiresAt and is forgotten", () => {
    saveSession({ token: "t", username: "a", expiresAt: new Date(Date.now() + 1000).toISOString() });
    expect(readSession()).not.toBeNull();
    expect(readSession(Date.now() + 2000)).toBeNull();
    expect(sessionStorage.length).toBe(0);
  });

  it("a 401 drops the session and reports expiry", async () => {
    login();
    const events: (string | undefined)[] = [];
    const stop = onSessionChange((s, reason) => events.push(s ? "saved" : reason));
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 401 }));
    await expect(api.holdings()).rejects.toMatchObject({ status: 401, kind: "unauthorized" });
    expect(readSession()).toBeNull();
    expect(events).toEqual(["expired"]);
    stop();
  });

  it("sends the bearer token and never calls protected routes without a session", async () => {
    const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValue(json([]));
    await expect(api.holdings()).rejects.toBeInstanceOf(ApiError);
    expect(fetch).not.toHaveBeenCalled();
    login();
    await api.holdings();
    expect(new Headers(fetch.mock.calls[0][1]?.headers).get("Authorization")).toBe("Bearer test-token");
  });

  it("maps problem details, network failures and unavailable services", async () => {
    login();
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(json({ detail: "Request validation failed", violations: { ticker: "invalid" } }, 400))
      .mockRejectedValueOnce(new TypeError("down"))
      .mockResolvedValueOnce(json({ detail: "Screener data is temporarily unavailable" }, 503));
    await expect(api.holdings()).rejects.toMatchObject({ kind: "invalid", violations: { ticker: "invalid" } });
    await expect(api.holdings()).rejects.toMatchObject({ kind: "network" });
    await expect(api.holdings()).rejects.toMatchObject({ kind: "unavailable", message: "Screener data is temporarily unavailable" });
  });
});

describe("format", () => {
  it("renders missing values as a dash, never as zero", () => {
    expect(f.score(null)).toBe("—");
    expect(f.score(0)).not.toBe("—");
    expect(f.figure(undefined, "USD")).toBe("—");
    expect(f.percentile(undefined)).toBe("—");
    expect(f.date("1900-01-01")).toBe("—");
  });

  it("recognizes momentum-only scores", () => {
    expect(f.isMomentumOnly(row({ profile: "FINANCIAL" }))).toBe(true);
    expect(f.isMomentumOnly(row({ profile: "UNKNOWN", eligible: false }))).toBe(false);
    expect(f.isMomentumOnly(row({ effectiveWeights: { value: 0, quality: 0, momentum: 1 } }))).toBe(true);
    expect(f.isMomentumOnly(row())).toBe(false);
    // Model 1.6.0 scores banks with Value/Quality; a bank without its capital anchor keeps momentum only.
    expect(f.isMomentumOnly(row({ profile: "BANK" }))).toBe(false);
    expect(f.isMomentumOnly(row({ profile: "BANK", effectiveWeights: { value: 0, quality: 0, momentum: 1 } }))).toBe(true);
    expect(f.profileLabel("BANK")).toBe("Bancă");
    expect(f.metricLabel("cet1")).toBe("Rata CET1");
  });

  it("explains known reason codes and keeps unknown ones verbatim", () => {
    expect(f.reason("INACTIVE_OR_UNSUPPORTED_SECURITY:DELISTED:2026-10-06")).toBe("titlu inactiv sau nesuportat (DELISTED:2026-10-06)");
    expect(f.reason("SOMETHING_NEW")).toBe("SOMETHING_NEW");
    expect(f.reason("REVENUE_TTM:NOT_REPORTED")).toBe("nu este raportat (REVENUE_TTM)");
    expect(f.reason("MISSING_INPUT:fcf")).toBe("lipsește componenta fcf");
    expect(f.period("TTM to 2026-06-30")).toBe("12 luni până la 30 iunie 2026");
    expect(f.period("252 sessions to 2026-10-30")).toBe("252 ședințe până la 30 octombrie 2026");
  });
});

describe("rankings filters", () => {
  it("reads valid URL filters and falls back on invalid ones", () => {
    const filters = readFilters(new URLSearchParams(`runId=${RUN_ID}&eligibility=EXCLUDED&sort=VALUE&page=2&size=999&universe=bad`));
    expect(filters).toMatchObject({ runId: RUN_ID, eligibility: "EXCLUDED", sort: "VALUE", page: 2, size: 50, universe: "UNION" });
  });
});

describe("export", () => {
  it("quotes separators and neutralizes spreadsheet formulas, keeping negative numbers", () => {
    const csv = toCsv([row({ symbol: "=HYPERLINK(1)", sector: "A, B", valueScore: -0.25, rank: null })]);
    const line = csv.split("\r\n")[1];
    expect(line).toContain("'=HYPERLINK(1)");
    expect(line).toContain('"A, B"');
    expect(line).toContain(",-0.25,");
    expect(line).toContain("PARTIAL,,50.97");
  });

  it("collects every page of the pinned run and refuses a changed publication or too many rows", async () => {
    const fetchPage = vi.fn()
      .mockResolvedValueOnce(page([row()], { totalElements: 2, totalPages: 2 }))
      .mockResolvedValueOnce(page([row({ symbol: "MSFT" })], { totalElements: 2, totalPages: 2 }));
    const result = await collect(fetchPage, {}, RUN_ID);
    expect(result.rows.map((r) => r.symbol)).toEqual(["AAPL", "MSFT"]);
    expect(fetchPage.mock.calls.every(([q]) => q.runId === RUN_ID && q.size === 200)).toBe(true);
    await expect(collect(vi.fn().mockResolvedValue(page([], { run: { ...page([]).run!, id: "other" } })), {}, RUN_ID))
      .rejects.toThrow("Publicația s-a schimbat");
    await expect(collect(vi.fn().mockResolvedValue(page([], { totalElements: MAX_ROWS + 1 })), {}, RUN_ID))
      .rejects.toThrow("limita");
  });
});

describe("portfolio validation", () => {
  it("mirrors the API constraints", () => {
    const today = new Date("2026-11-06T12:00:00Z");
    expect(validateHolding({ ticker: "AAPL", quantity: "2.5", entryPrice: "195.1250", purchasedAt: "2026-05-10" }, today)).toEqual({});
    const errors = validateHolding({ ticker: "TOO-LONG-TICKER", quantity: "0", entryPrice: "1.23456", purchasedAt: "2027-01-01" }, today);
    expect(Object.keys(errors).sort()).toEqual(["entryPrice", "purchasedAt", "quantity", "ticker"]);
  });
});
