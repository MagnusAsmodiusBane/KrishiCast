import { useMemo, useState } from "react";
import { Link, Navigate, useParams } from "react-router";
import { useCrops, useDistrictShapes, useForecasts, type ForecastRow } from "../api/client";
import { CropSwitcher } from "../components/CropSwitcher";
import { IndiaMap } from "../components/IndiaMap";
import { SeasonStrip } from "../components/SeasonStrip";
import { Loading, Problem } from "../components/States";
import { cropName, hectares, seasonLabel, signedPct, tha, titleCase } from "../lib/format";

/** Districts below this area give erratic yields and huge % swings: shown on the map,
 *  but left out of the biggest drops and gains. */
export const MIN_AREA_HA = 5000;

/** Districts big enough to rank, most negative change first (input order kept). */
export function rankable(rows: ForecastRow[], minArea = MIN_AREA_HA): ForecastRow[] {
  const big = rows.filter((r) => (r.area_ha ?? 0) >= minArea);
  return big.length >= 6 ? big : rows; // a crop grown only in small patches: rank all
}

/** "/" opens the crop whose season is under way (else the first published one). */
export function HomeRedirect() {
  const crops = useCrops();
  if (crops.isPending) return <Loading label="Loading crops" />;
  if (crops.isError) return <Problem error={crops.error} />;
  const published = crops.data.filter((c) => c.latest_run);
  const live = published.find((c) => c.latest_run!.season_observed < 0.999);
  const pick = live ?? published[0] ?? crops.data[0];
  return <Navigate to={`/map/${pick?.crop ?? "wheat"}`} replace />;
}

function Ranked({ title, rows, crop }: { title: string; rows: ForecastRow[]; crop: string }) {
  return (
    <section>
      <h2>{title}</h2>
      <ol className="ranked">
        {rows.map((r) => (
          <li key={r.district_id}>
            <Link to={`/forecast/${crop}/${r.district_id}`}>
              <span className="place">
                {r.name}
                <small>
                  {titleCase(r.state)}, {tha(r.nowcast_t_ha)}, {hectares(r.area_ha)}
                </small>
              </span>
              <span className={`change ${r.change_vs_trend_pct < 0 ? "down" : "up"}`}>
                {signedPct(r.change_vs_trend_pct)}
              </span>
            </Link>
          </li>
        ))}
      </ol>
    </section>
  );
}

function Search({ rows, crop }: { rows: ForecastRow[]; crop: string }) {
  const [q, setQ] = useState("");
  const hits = useMemo(() => {
    const t = q.trim().toLowerCase();
    if (t.length < 2) return [];
    return rows.filter((r) => r.name.toLowerCase().includes(t)).slice(0, 8);
  }, [q, rows]);
  return (
    <section className="search">
      <h2>
        <label htmlFor="district-search">Find a district</label>
      </h2>
      <input
        id="district-search"
        type="search"
        placeholder="Type a district name"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        autoComplete="off"
      />
      {q.trim().length >= 2 && (
        <ul aria-live="polite">
          {hits.map((r) => (
            <li key={r.district_id}>
              <Link to={`/forecast/${crop}/${r.district_id}`}>
                {r.name}, <span className="muted">{titleCase(r.state)}</span>
              </Link>
            </li>
          ))}
          {hits.length === 0 && <li className="muted small">No {cropName(crop).toLowerCase()} forecast for that name.</li>}
        </ul>
      )}
    </section>
  );
}

export function MapPage() {
  const { crop = "wheat" } = useParams();
  const crops = useCrops();
  const forecasts = useForecasts(crop);
  const shapes = useDistrictShapes();
  const months = crops.data?.find((c) => c.crop === crop)?.season_months ?? [];

  const name = cropName(crop);
  const ranked = forecasts.data ? rankable(forecasts.data.forecasts) : [];
  const notPublished = (
    <>
      <h1>{name} hasn't been published yet</h1>
      <p>Forecasts appear here once `krishicast publish` has run for {name.toLowerCase()}.</p>
    </>
  );

  return (
    <>
      {crops.data && <CropSwitcher crops={crops.data} />}
      {forecasts.isPending && <Loading label={`Loading ${name} forecasts`} />}
      {forecasts.isError && <Problem error={forecasts.error} notFound={notPublished} />}
      {forecasts.data && (
        <>
          <header className="season">
            <div className="season-head">
              <h1>
                {name} {seasonLabel(forecasts.data.run.season_year, months)}
              </h1>
              <p className="muted">
                {forecasts.data.forecasts.length} districts, each compared with its own long-run trend.
              </p>
            </div>
            <SeasonStrip run={forecasts.data.run} months={months} />
          </header>
          {/* Ranked lists only include districts with real acreage. */}
          <div className="map-layout">
            {shapes.data ? (
              <IndiaMap shapes={shapes.data} forecasts={forecasts.data.forecasts} crop={crop} />
            ) : shapes.isError ? (
              <Problem error={shapes.error} />
            ) : (
              <Loading label="Loading the map" />
            )}
            <aside className="side">
              <Search rows={forecasts.data.forecasts} crop={crop} />
              <Ranked title="Biggest drops" rows={ranked.slice(0, 6)} crop={crop} />
              <Ranked title="Biggest gains" rows={[...ranked].reverse().slice(0, 6)} crop={crop} />
              <p className="muted small" style={{ marginTop: "0.75rem" }}>
                {ranked.length < forecasts.data.forecasts.length
                  ? `Among the ${ranked.length} districts with at least ${hectares(MIN_AREA_HA)} of ${name.toLowerCase()} in the latest published year. Smaller districts are on the map, but their yields swing too much to rank.`
                  : `All ${ranked.length} districts.`}
              </p>
            </aside>
          </div>
        </>
      )}
    </>
  );
}
