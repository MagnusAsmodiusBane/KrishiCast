import { Link, useParams } from "react-router";
import { useCrops, useForecastDetail, useYields } from "../api/client";
import { SeasonRunsChart, YieldHistoryChart } from "../components/Charts";
import { RangeBar } from "../components/RangeBar";
import { SeasonStrip } from "../components/SeasonStrip";
import { Loading, Problem } from "../components/States";
import { Waterfall } from "../components/Waterfall";
import { cropName, hectares, seasonLabel, titleCase } from "../lib/format";

export function ForecastPage() {
  const { crop = "", districtId = "" } = useParams();
  const detail = useForecastDetail(crop, districtId);
  const yields = useYields(districtId, crop);
  const crops = useCrops();
  const months = crops.data?.find((c) => c.crop === crop)?.season_months ?? [];
  const name = cropName(crop);

  if (detail.isPending) return <Loading label="Loading the forecast" />;
  if (detail.isError) {
    return (
      <Problem
        error={detail.error}
        notFound={
          <>
            <h1>No {name.toLowerCase()} forecast for this district</h1>
            <p>
              It may not grow {name.toLowerCase()}, or its yields aren't reported. <Link to={`/map/${crop}`}>Back to the {name.toLowerCase()} map</Link>
            </p>
          </>
        }
      />
    );
  }
  const d = detail.data;
  const { run } = d;
  const change = d.change_vs_trend_pct;
  const direction = Math.abs(change) < 0.5 ? "in line with" : change < 0 ? "below" : "above";

  return (
    <article>
      <p className="crumbs">
        <Link to={`/map/${crop}`}>{name} map</Link>
      </p>
      <header className="district-head">
        <h1>{d.district.name}</h1>
        <p>
          {titleCase(d.district.state)}, {name.toLowerCase()} {seasonLabel(run.season_year, months)}
        </p>
        {d.area_ha != null && (
          <p className="small">
            {hectares(d.area_ha)} sown in {run.season_year - run.history_lag}, the latest published year.
          </p>
        )}
      </header>

      <section className="headline" aria-label="Forecast">
        <div className="figure">
          <div>
            <span className="value">{d.nowcast_t_ha.toFixed(2)}</span>
            <span className="unit">t/ha</span>
          </div>
          <p className="caption">
            {direction === "in line with" ? (
              <>In line with the district's trend</>
            ) : (
              <>
                <span className={change < 0 ? "down" : "up"}>{Math.abs(change).toFixed(1)}%</span> {direction} the
                district's trend
              </>
            )}
          </p>
        </div>
        <RangeBar
          nowcast={d.nowcast_t_ha}
          lower={d.lower_t_ha}
          upper={d.upper_t_ha}
          trend={d.trend_t_ha}
          latest={d.latest_yield_t_ha}
          latestYear={run.season_year - run.history_lag}
          coverage={run.coverage}
        />
      </section>

      {months.length > 0 && (
        <div style={{ marginBottom: "2rem" }}>
          <SeasonStrip run={run} months={months} />
        </div>
      )}

      <div className="panels">
        <section className="panel wide">
          <h2>Why this forecast</h2>
          <p>
            Each row moves the forecast away from the trend, in t/ha. They add up exactly. Large opposite rows often
            belong together: here the crop's usual adjustment and the recent yield history are the model weighing the
            same evidence from two sides.
          </p>
          <Waterfall trend={d.trend_t_ha} nowcast={d.nowcast_t_ha} drivers={d.drivers} />
        </section>

        <section className="panel">
          <h2>Yield history</h2>
          <p>
            Official yields (DES). The latest published year is {run.latest_yield_year}; the hatched years aren't out
            yet, which is why the forecast leans on older data.
          </p>
          {yields.data ? (
            <YieldHistoryChart
              yields={yields.data}
              seasonYear={run.season_year}
              latestYieldYear={run.latest_yield_year}
              nowcast={d.nowcast_t_ha}
              lower={d.lower_t_ha}
              upper={d.upper_t_ha}
            />
          ) : (
            <Loading label="Loading yield history" />
          )}
        </section>

        <section className="panel">
          <h2>How the forecast moved</h2>
          <p>Each update uses the weather observed so far and fills in the rest from past seasons.</p>
          <SeasonRunsChart runs={d.season_runs} />
        </section>
      </div>
    </article>
  );
}
