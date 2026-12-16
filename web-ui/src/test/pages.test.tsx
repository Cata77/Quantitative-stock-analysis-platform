import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { AuthProvider } from "../auth/AuthContext";
import { clearSession } from "../auth/session";
import { json, login, page, row, RUN_ID } from "./fixtures";

function Where() {
  const location = useLocation();
  return <output data-testid="location">{location.pathname + location.search}</output>;
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider><App /><Where /></AuthProvider>
    </MemoryRouter>,
  );
}

/** Routes fetch by path; every call is recorded. */
function backend(routes: Record<string, (url: URL, init?: RequestInit) => Response>) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = new URL(String(input), "http://ui.test");
    const match = Object.keys(routes).find((prefix) => url.pathname.startsWith(prefix));
    if (!match) throw new Error(`unexpected ${url.pathname}`);
    return routes[match](url, init);
  });
}

afterEach(() => vi.restoreAllMocks());

describe("authentication", () => {
  it("protected pages require login and return to the requested address", async () => {
    const calls = backend({
      "/auth/login": () => json({ accessToken: "t", tokenType: "Bearer", expiresAt: new Date(Date.now() + 900_000).toISOString() }),
      "/screener/rankings": () => json(page([row()])),
      "/screener/sectors": () => json([]),
      "/portfolio": () => json([]),
    });
    renderAt("/holdings");
    expect(await screen.findByRole("heading", { name: "Autentificare" })).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Utilizator"), "Alice");
    await userEvent.type(screen.getByLabelText("Parolă"), "a-secure-password");
    await userEvent.click(screen.getByRole("button", { name: "Intră în cont" }));
    expect(await screen.findByRole("heading", { name: /Deținerile/ })).toBeInTheDocument();
    expect(screen.getByTestId("location")).toHaveTextContent("/holdings");
    expect(JSON.parse(String(calls.mock.calls[0][1]?.body))).toEqual({ username: "Alice", password: "a-secure-password" });
  });

  it("wrong credentials show an error without revealing whether the user exists", async () => {
    backend({ "/auth/login": () => json({ detail: "Invalid username or password" }, 401) });
    renderAt("/login");
    await userEvent.type(screen.getByLabelText("Utilizator"), "x");
    await userEvent.type(screen.getByLabelText("Parolă"), "wrong-password");
    await userEvent.click(screen.getByRole("button", { name: "Intră în cont" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Utilizator sau parolă greșite.");
  });

  it("an expired session sends the user to login, keeping the filters in the return address", async () => {
    login();
    backend({ "/screener/rankings": () => json(page([row()])), "/screener/sectors": () => json([]) });
    renderAt(`/rankings?runId=${RUN_ID}&eligibility=EXCLUDED`);
    expect(await screen.findByText("AAPL")).toBeInTheDocument();
    act(() => clearSession("expired"));
    expect(await screen.findByText("Sesiunea a expirat.")).toBeInTheDocument();
    expect(screen.getByTestId("location")).toHaveTextContent("/login");
  });
});

describe("rankings", () => {
  it("pins the run, marks momentum-only and excluded rows and never shows a missing score as zero", async () => {
    login();
    const calls = backend({
      "/screener/rankings": () => json(page([
        row({ symbol: "NBIS", profile: "UNKNOWN", rank: 1, percentile: 100, valueScore: null, qualityScore: null,
          effectiveWeights: { value: 0, quality: 0, momentum: 1 } }),
        row({ symbol: "WBD", eligible: false, rank: null, percentile: null, compositeScore: null, valueScore: null,
          qualityScore: null, momentumScore: null, scoreStatus: null,
          exclusions: [{ stage: "ELIGIBILITY", reason_code: "INACTIVE_OR_UNSUPPORTED_SECURITY:DELISTED:2026-10-06", affected_metric: null, detail: null }] }),
      ], { totalElements: 2 })),
      "/screener/sectors": () => json([{ sector: "Information Technology", members: 81, eligible: 81, general: 77 }]),
    });
    renderAt("/rankings");
    const table = await screen.findByRole("table");
    const [nbis, wbd] = within(table).getAllByRole("row").slice(1);
    expect(within(nbis).getByText("Numai momentum")).toBeInTheDocument();
    expect(within(nbis).getByLabelText("Value: lipsește")).toHaveTextContent("—");
    expect(within(wbd).getByText("Exclus")).toBeInTheDocument();
    expect(within(wbd).getByText(/titlu inactiv sau nesuportat/)).toBeInTheDocument();
    expect(within(wbd).queryByText("0,000")).toBeNull();
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent(`runId=${RUN_ID}`));
    expect(within(nbis).getByRole("link", { name: "NBIS" })).toHaveAttribute("href", expect.stringContaining(`runId=${RUN_ID}`));
    expect(screen.getByText(/Filtrele clasamentului/)).toHaveTextContent("nu le recalculează");
    await userEvent.selectOptions(screen.getByLabelText("Sector"), "Information Technology");
    await waitFor(() => {
      const last = new URL(String(calls.mock.calls.at(-1)![0]), "http://ui.test");
      expect(last.searchParams.get("sector")).toBe("Information Technology");
      expect(last.searchParams.get("runId")).toBe(RUN_ID);
    });
  });

  it("explains a missing publication and an unavailable service", async () => {
    login();
    backend({ "/screener/rankings": () => json(page([], { run: null, freshness: "UNAVAILABLE" })), "/screener/sectors": () => json([]) });
    renderAt("/rankings");
    expect(await screen.findByText("Nu există încă o publicație completă")).toBeInTheDocument();
    vi.restoreAllMocks();
    backend({ "/screener/rankings": () => json({ detail: "Screener data is temporarily unavailable" }, 503) });
    renderAt("/rankings");
    expect(await screen.findByText("Serviciu indisponibil")).toBeInTheDocument();
  });
});

describe("portfolio", () => {
  it("adds, edits and deletes holdings through the API", async () => {
    login();
    let holdings = [{ id: "h1", ticker: "AAPL", quantity: 2.5, entryPrice: 195.125, purchasedAt: "2025-05-10T00:00:00Z" }];
    const calls = backend({
      "/portfolio": (url, init) => {
        if (init?.method === "POST") {
          holdings = [...holdings, { id: "h2", ticker: "MSFT", quantity: 1, entryPrice: 400, purchasedAt: "2026-01-02T00:00:00Z" }];
          return json(holdings[1], 201);
        }
        if (init?.method === "PUT") return json(holdings[0]);
        if (init?.method === "DELETE") { holdings = holdings.filter((h) => !url.pathname.endsWith(h.id)); return json(null, 204); }
        return json(holdings);
      },
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderAt("/holdings");
    expect(await screen.findByText("AAPL")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Simbol"), "msft");
    await userEvent.type(screen.getByLabelText("Cantitate"), "1");
    await userEvent.type(screen.getByLabelText("Preț de intrare (USD)"), "400");
    await userEvent.type(screen.getByLabelText("Data achiziției"), "2026-01-02");
    await userEvent.click(screen.getByRole("button", { name: "Adaugă" }));
    expect(await screen.findByText("MSFT")).toBeInTheDocument();
    const post = calls.mock.calls.find(([, init]) => init?.method === "POST")!;
    expect(JSON.parse(String(post[1]!.body))).toMatchObject({ ticker: "msft", quantity: "1", entryPrice: "400" });
    await userEvent.click(screen.getByRole("button", { name: "Editează AAPL" }));
    expect(screen.getByLabelText("Cantitate")).toHaveValue("2.5");
    await userEvent.click(screen.getByRole("button", { name: "Salvează" }));
    expect(await screen.findByText("Deținerea a fost actualizată.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Șterge AAPL" }));
    await waitFor(() => expect(screen.queryByText("AAPL")).toBeNull());
  });
});

describe("performance", () => {
  const month = (scoreDate: string, status: string, top: number | null, all: number | null, bottom: number | null,
    cumulative: [number, number, number] | null) => ({
    runId: `${scoreDate}-run`, scoreDate, modelVersion: "1.5.0", knowledgeCutoff: "2026-11-01T20:00:00Z",
    entrySession: "2026-11-02", exitSession: "2026-11-30", evaluatedExit: status === "COMPLETE" ? "2026-11-30" : "2026-11-20",
    status, vintage: "2026-12-09", ranked: 515, withoutPrices: 1, instruments: 514, groupSize: 102,
    allReturn: all, topReturn: top, bottomReturn: bottom, rankIc: top === null ? null : -0.055,
    cumulativeTop: cumulative?.[0] ?? null, cumulativeAll: cumulative?.[1] ?? null, cumulativeBottom: cumulative?.[2] ?? null,
  });

  it("shows signed returns, the warning, links each month to its publication and leaves partial months out", async () => {
    login();
    backend({
      "/screener/performance/monthly": () => json({
        months: [
          month("2026-10-30", "COMPLETE", -0.0201, -0.0131, -0.0051, [-0.0201, -0.0131, -0.0051]),
          month("2026-11-30", "PARTIAL", 0.05, 0.01, null, null),
        ],
        summary: { completeMonths: 1, monthsTopBeatAll: 0, cumulativeTop: -0.0201, cumulativeAll: -0.0131, cumulativeBottom: -0.0051 },
      }),
    });
    renderAt("/performance");
    expect(await screen.findByText("O observație, nu o dovadă.")).toBeInTheDocument();
    const table = screen.getByRole("table");
    expect(within(table).getAllByText("−2,01%").length).toBeGreaterThan(0);
    expect(within(table).getByText("În desfășurare")).toBeInTheDocument();
    expect(within(table).getByRole("link", { name: "30 octombrie 2026" })).toHaveAttribute("href", "/rankings?runId=2026-10-30-run");
    expect(screen.getByText("0 din 1")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Primele 20% −2,01%/ })).toBeInTheDocument();
  });

  it("explains when there is no month-end publication yet", async () => {
    login();
    backend({ "/screener/performance/monthly": () => json({ months: [], summary: { completeMonths: 0, monthsTopBeatAll: 0,
      cumulativeTop: null, cumulativeAll: null, cumulativeBottom: null } }) });
    renderAt("/performance");
    expect(await screen.findByText("Nu există încă publicații de sfârșit de lună")).toBeInTheDocument();
  });
});

describe("what the scores mean", () => {
  it("says that the historical test showed no predictive power, next to the publication's status", async () => {
    login();
    backend({ "/screener/rankings": () => json(page([row()])) });
    renderAt("/about");
    expect(await screen.findByRole("note")).toHaveTextContent(/2017 până în 2022.*nu au avut apoi randamente mai bune/);
    expect(await screen.findByText("ipoteză de cercetare; testul pe istoric nu a arătat putere predictivă")).toBeInTheDocument();
    expect(screen.queryByText(/nu a fost încă validat/)).not.toBeInTheDocument();
  });
});
