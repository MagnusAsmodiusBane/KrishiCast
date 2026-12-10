import { scaleLinear } from "d3-scale";
import { useAccuracy } from "../api/client";
import { Loading, Problem } from "../components/States";
import { cropName, pct } from "../lib/format";

type SkillRow = { method: string; fraction: number; crop: string; skill_vs_trend: number; n: number };
type CoverageRow = { crop: string; coverage: number; mean_width_t_ha: number; n: number };
type MetricRow = { model: string; rmse_t_ha: number; skill_vs_trend: number; n: number };

const W = 640;
const H = 300;
const M = { top: 16, right: 110, bottom: 36, left: 46 };

function SkillChart({ rows }: { rows: SkillRow[] }) {
  const data = rows.filter((r) => r.method === "all");
  const crops = [...new Set(data.map((r) => r.crop))];
  const ys = data.map((r) => r.skill_vs_trend);
  const x = scaleLinear().domain([0, 1]).range([M.left, W - M.right]);
  const y = scaleLinear().domain([Math.min(0, ...ys), Math.max(...ys)]).nice().range([H - M.bottom, M.top]);
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Skill versus the trend at each stage of the season">
      <g className="axis">
        {y.ticks(5).map((t) => (
          <g key={t}>
            <line x1={M.left} x2={W - M.right} y1={y(t)} y2={y(t)} strokeDasharray={t === 0 ? undefined : "2 4"} />
            <text x={M.left - 6} y={y(t)} dy="0.32em" textAnchor="end">{pct(t)}</text>
          </g>
        ))}
        {[0, 0.25, 0.5, 0.75, 1].map((t) => (
          <text key={t} x={x(t)} y={H - 14} textAnchor="middle">{pct(t)}</text>
        ))}
        <text x={(M.left + W - M.right) / 2} y={H} textAnchor="middle">share of the season observed</text>
      </g>
      {crops.map((c) => {
        const pts = data.filter((r) => r.crop === c).sort((a, b) => a.fraction - b.fraction);
        const all = c === "all";
        return (
          <path
            key={c}
            d={pts.map((p, i) => `${i ? "L" : "M"}${x(p.fraction)},${y(p.skill_vs_trend)}`).join("")}
            fill="none"
            stroke={all ? "var(--ink)" : "var(--silt)"}
            strokeWidth={all ? 3 : 1.25}
          />
        );
      })}
      {endLabels(data, y).map((l) => (
        <text key={l.crop} x={x(1) + 8} y={l.y} dy="0.32em"
          style={l.crop === "all" ? { fontWeight: 700, fill: "var(--ink)" } : undefined}>
          {l.crop === "all" ? "All crops" : cropName(l.crop)}
        </text>
      ))}
    </svg>
  );
}

/** Line-end labels, nudged apart so none overlap (at least 14px between them). */
export function endLabels(rows: SkillRow[], y: (v: number) => number, gap = 14) {
  const last = new Map<string, number>();
  for (const r of rows) if (r.fraction === 1) last.set(r.crop, y(r.skill_vs_trend));
  const labels = [...last].map(([crop, at]) => ({ crop, y: at })).sort((a, b) => a.y - b.y);
  for (let i = 1; i < labels.length; i++) {
    labels[i]!.y = Math.max(labels[i]!.y, labels[i - 1]!.y + gap);
  }
  return labels;
}

export function AccuracyPage() {
  const acc = useAccuracy();
  if (acc.isPending) return <Loading label="Loading accuracy results" />;
  if (acc.isError) return <Problem error={acc.error} />;
  const a = acc.data;
  const info = (a.model_info ?? {}) as { history_lag?: number; training_years?: number[] };
  const lag = info.history_lag ?? 1;
  const skill = (a.nowcast_skill ?? []) as SkillRow[];
  const coverage = (a.interval_coverage ?? []) as CoverageRow[];
  const metrics = (a.model_metrics ?? []) as MetricRow[];
  const overall = metrics.find((m) => m.model === "lightgbm");
  const trend = metrics.find((m) => m.model === "trend");

  return (
    <article className="prose" style={{ maxWidth: "52rem" }}>
      <h1>How good are the forecasts?</h1>
      <p style={{ marginTop: "0.75rem" }}>
        Every number here comes from replaying past seasons (2015–2022) with models trained only on earlier years, and
        with only the yields that would have been published at the time: {lag} {lag === 1 ? "year" : "years"} behind the
        season, as they are for the live forecasts.
      </p>

      {overall && trend && (
        <>
          <h2>Against the trend line</h2>
          <p>
            The simplest forecast is each district's long-run trend. The model's typical error is{" "}
            <strong>{overall.rmse_t_ha.toFixed(2)} t/ha</strong> against {trend.rmse_t_ha.toFixed(2)} t/ha for the trend: {" "}
            {pct(overall.skill_vs_trend, 1)} better, over {overall.n.toLocaleString("en-IN")} district-seasons.
          </p>
          <table className="data">
            <thead>
              <tr><th>Forecast</th><th>Typical error (t/ha)</th><th>Better than trend</th></tr>
            </thead>
            <tbody>
              {metrics.map((m) => (
                <tr key={m.model} className={m.model === "lightgbm" ? "total" : undefined}>
                  <td>{{ lightgbm: "KrishiCast model", trend: "District trend", last_year: "Latest published yield" }[m.model] ?? m.model}</td>
                  <td>{m.rmse_t_ha.toFixed(3)}</td>
                  <td>{pct(m.skill_vs_trend, 1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      {skill.length > 0 && (
        <>
          <h2>Through the season</h2>
          <p>
            A forecast made at sowing knows nothing about this season's weather; one made at harvest knows all of it. The
            model already beats the trend before sowing, from recent yields, soil and area. Weather adds the rest as it
            arrives.
          </p>
          <figure style={{ margin: "1rem 0 0" }}>
            <SkillChart rows={skill} />
          </figure>
        </>
      )}

      {coverage.length > 0 && (
        <>
          <h2>Are the ranges honest?</h2>
          <p>
            Each forecast comes with a range meant to contain the actual yield 8 times out of 10. Here is how often it did.
          </p>
          <table className="data">
            <thead>
              <tr><th>Crop</th><th>Inside the range</th><th>Average width (t/ha)</th></tr>
            </thead>
            <tbody>
              {coverage.map((c) => (
                <tr key={c.crop} className={c.crop === "all" ? "total" : undefined}>
                  <td>{c.crop === "all" ? "All crops" : cropName(c.crop)}</td>
                  <td>{pct(c.coverage, 1)}</td>
                  <td>{c.mean_width_t_ha.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="note">
            The ranges are wide because official yields arrive years late and district records are noisy. They are
            built to be right about 80% of the time, not to look precise.
          </p>
        </>
      )}

      <h2>What didn't work</h2>
      <ul>
        <li>
          Choosing past seasons by El Niño state (the 8 most similar years) did not beat using every past season, at any
          stage. It is available as an option but isn't the default.
        </li>
        <li>
          The first live run assumed last season's yield was known, as in the backtest. It never is: forecasts came out
          shifted low. Training, testing and live forecasts now use the same publication delay.
        </li>
      </ul>
    </article>
  );
}
