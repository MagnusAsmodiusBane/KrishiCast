import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import type { ForecastDetail } from "../api/client";
import { ForecastPage } from "./ForecastPage";
import { MapPage, rankable } from "./MapPage";

const run = {
  run_id: 12, crop: "wheat", season_year: 2026, as_of: "2026-12-01", season_observed: 0.21, method: "all",
  analog_years: [2001, 2002, 2003], nino_state: 2.28, history_lag: 4, latest_yield_year: 2022, coverage: 0.8,
  model_version: "test", created_at: "2026-12-09T10:00:00Z",
};
const detail: ForecastDetail = {
  run,
  district: { district_id: "punjab--ludhiana", name: "Ludhiana", state: "PUNJAB", lat: 30.8, lon: 75.8 },
  trend_t_ha: 4.838, nowcast_t_ha: 4.79, lower_t_ha: 4.37, upper_t_ha: 5.43,
  scenario_p10_t_ha: 4.48, scenario_p90_t_ha: 5.02, change_vs_trend_pct: -0.99, latest_yield_t_ha: 4.59, area_ha: 244700,
  drivers: [
    { driver: "Recent yield history", detail: "2022 4.59, 5-yr avg 4.81 t/ha", impact_t_ha: -1.404 },
    { driver: "Usual adjustment for this crop", detail: "", impact_t_ha: 0.932 },
    { driver: "Other smaller effects", detail: "8 more", impact_t_ha: 0.424 },
  ],
  season_runs: [{ run_id: 12, as_of: "2026-12-01", season_observed: 0.21, nowcast_t_ha: 4.79, lower_t_ha: 4.37, upper_t_ha: 5.43 }],
  recent_yields: [],
};
const crops = [{ crop: "wheat", season_months: [11, 12, 1, 2, 3], latest_run: run }];
const routes: Record<string, unknown> = {
  "/api/v1/crops": crops,
  "/api/v1/forecasts/wheat/punjab--ludhiana": detail,
  "/api/v1/districts/punjab--ludhiana/yields?crop=wheat": [
    { year: 2021, yield_t_ha: 4.28, area_ha: 1, production_t: 1, quality_flag: null },
    { year: 2022, yield_t_ha: 4.59, area_ha: 1, production_t: 1, quality_flag: null },
  ],
  "/api/v1/forecasts/wheat": {
    run,
    forecasts: [
      { district_id: "punjab--ludhiana", name: "Ludhiana", state: "PUNJAB", trend_t_ha: 4.84, nowcast_t_ha: 4.79, lower_t_ha: 4.37, upper_t_ha: 5.43, change_vs_trend_pct: -1, area_ha: 244700 },
    ],
  },
  "/api/v1/districts/geojson": { type: "FeatureCollection", features: [] },
};

function renderAt(path: string) {
  vi.stubGlobal("fetch", async (url: string) => {
    const body = routes[url];
    return new Response(JSON.stringify(body ?? { detail: "Not found" }), { status: body ? 200 : 404 });
  });
  const router = createMemoryRouter(
    [
      { path: "/map/:crop", element: <MapPage /> },
      { path: "/forecast/:crop/:districtId", element: <ForecastPage /> },
    ],
    { initialEntries: [path] },
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("forecast page", () => {
  it("shows the forecast, its range and reasons that add up", async () => {
    renderAt("/forecast/wheat/punjab--ludhiana");
    expect(await screen.findByRole("heading", { level: 1, name: "Ludhiana" })).toBeInTheDocument();
    expect(screen.getByText("Punjab, wheat 2026–27")).toBeInTheDocument();
    expect(screen.getByText("2,44,700 ha sown in 2022, the latest published year.")).toBeInTheDocument();
    expect(screen.getByText("80% range 4.37–5.43 t/ha")).toBeInTheDocument();
    const reasons = screen.getByRole("table", { name: /Reasons for the forecast/ });
    expect(within(reasons).getByText("−1.40")).toBeInTheDocument();
    expect(within(reasons).getByText("+0.93")).toBeInTheDocument();
    expect(within(reasons).getByText("4.84")).toBeInTheDocument(); // trend
    expect(within(reasons).getByText("4.79")).toBeInTheDocument(); // forecast
    expect(screen.getByText(/Rest of the season filled from 3 past seasons/)).toBeInTheDocument();
    expect(screen.getByText(/One forecast so far this season/)).toBeInTheDocument();
  });

  it("explains a district without a forecast instead of failing", async () => {
    renderAt("/forecast/wheat/kerala--idukki");
    expect(await screen.findByText("No wheat forecast for this district")).toBeInTheDocument();
  });
});

describe("ranking", () => {
  const row = (id: string, change: number, area: number | null) => ({
    district_id: id, name: id, state: "X", trend_t_ha: 1, nowcast_t_ha: 1, lower_t_ha: null, upper_t_ha: null,
    change_vs_trend_pct: change, area_ha: area,
  });

  it("leaves out districts with little of the crop", () => {
    const rows = [row("tiny", 89, 300), ...Array.from({ length: 6 }, (_, i) => row(`big${i}`, i, 20000))];
    expect(rankable(rows).map((r) => r.district_id)).not.toContain("tiny");
  });

  it("ranks everything when a crop is only grown in small patches", () => {
    const rows = [row("a", 1, 300), row("b", 2, null)];
    expect(rankable(rows)).toHaveLength(2);
  });
});

describe("map page", () => {
  it("lists districts and offers a way back to them", async () => {
    renderAt("/map/wheat");
    expect(await screen.findByRole("heading", { level: 1, name: "Wheat 2026–27" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /Ludhiana/ })[0]).toHaveAttribute("href", "/forecast/wheat/punjab--ludhiana");
  });

  it("says when a crop hasn't been published", async () => {
    renderAt("/map/maize");
    expect(await screen.findByText("Maize hasn't been published yet")).toBeInTheDocument();
  });
});
