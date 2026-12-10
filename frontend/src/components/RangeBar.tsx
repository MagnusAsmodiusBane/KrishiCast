import { scaleLinear } from "d3-scale";
import { tha } from "../lib/format";

type Props = {
  nowcast: number;
  lower: number | null;
  upper: number | null;
  trend: number;
  latest: number | null;
  latestYear: number;
  coverage: number;
};

const W = 640;
const H = 74;
const Y = 30;

/** The forecast, its range, the trend and the latest published yield on one scale.
 *  Markers rather than in-chart labels: these values are often too close to label. */
export function RangeBar({ nowcast, lower, upper, trend, latest, latestYear, coverage }: Props) {
  const xs = [nowcast, trend, lower, upper, latest].filter((v): v is number => v != null);
  const lo = Math.min(...xs);
  const hi = Math.max(...xs);
  const pad = Math.max((hi - lo) * 0.1, 0.1);
  const x = scaleLinear().domain([lo - pad, hi + pad]).range([12, W - 12]);
  const ticks = x.ticks(6);
  return (
    <div>
      <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img"
        aria-label={`Forecast ${tha(nowcast)}, ${Math.round(coverage * 100)}% range ${tha(lower)} to ${tha(upper)}, trend ${tha(trend)}`}>
        <g className="axis">
          <line x1={12} x2={W - 12} y1={Y} y2={Y} />
          {ticks.map((t) => (
            <g key={t} transform={`translate(${x(t)},0)`}>
              <line y1={Y + 14} y2={Y + 18} />
              <text y={Y + 32} textAnchor="middle">{t.toFixed(1)}</text>
            </g>
          ))}
        </g>
        {lower != null && upper != null && (
          <rect x={x(lower)} width={Math.max(x(upper) - x(lower), 2)} y={Y - 11} height={22} rx={3}
            fill="var(--straw-wash)" stroke="var(--straw)" strokeWidth={1.5} />
        )}
        <line x1={x(trend)} x2={x(trend)} y1={Y - 19} y2={Y + 19} stroke="var(--ink-soft)" strokeWidth={2} strokeDasharray="3 3" />
        {latest != null && (
          <path d={`M${x(latest)},${Y - 8} l7,8 l-7,8 l-7,-8 Z`} fill="var(--sheet)" stroke="var(--ink)" strokeWidth={1.5} />
        )}
        <circle cx={x(nowcast)} cy={Y} r={7} fill="var(--ink)" stroke="var(--sheet)" strokeWidth={2} />
      </svg>
      <ul className="season-key" style={{ listStyle: "none", padding: 0, margin: "0.25rem 0 0" }}>
        <li><span className="swatch" style={{ background: "var(--ink)", borderRadius: "50%" }} aria-hidden />Forecast {tha(nowcast)}</li>
        {lower != null && upper != null && (
          <li><span className="swatch" style={{ background: "var(--straw-wash)", borderColor: "var(--straw)" }} aria-hidden />
            {Math.round(coverage * 100)}% range {lower.toFixed(2)}–{tha(upper)}</li>
        )}
        <li><span className="swatch" style={{ background: "repeating-linear-gradient(90deg, var(--ink-soft) 0 3px, transparent 3px 6px)", border: 0, height: 2, verticalAlign: 4 }} aria-hidden />Trend {tha(trend)}</li>
        {latest != null && (
          <li><span className="swatch" style={{ transform: "rotate(45deg) scale(0.75)" }} aria-hidden />{latestYear} yield {tha(latest)}</li>
        )}
      </ul>
    </div>
  );
}
