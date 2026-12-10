import { scaleLinear, scaleTime } from "d3-scale";
import type { RunPoint, YieldPoint } from "../api/client";
import { longDate, tha } from "../lib/format";

const W = 640;
const H = 240;
const M = { top: 14, right: 16, bottom: 30, left: 40 };

function YAxis({ y, ticks }: { y: (v: number) => number; ticks: number[] }) {
  return (
    <g className="axis">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={M.left} x2={W - M.right} y1={y(t)} y2={y(t)} strokeDasharray="2 4" />
          <text x={M.left - 6} y={y(t)} dy="0.32em" textAnchor="end">{t.toFixed(1)}</text>
        </g>
      ))}
    </g>
  );
}

/** How this season's forecast moved as weekly updates came in. */
export function SeasonRunsChart({ runs }: { runs: RunPoint[] }) {
  if (runs.length < 2) {
    return (
      <p className="muted small">
        One forecast so far this season (weather to {runs[0] ? longDate(runs[0].as_of) : "–"}). This chart fills in as
        new weather arrives and the forecast is updated.
      </p>
    );
  }
  const dates = runs.map((r) => new Date(`${r.as_of}T00:00:00`));
  const vals = runs.flatMap((r) => [r.nowcast_t_ha, r.lower_t_ha ?? r.nowcast_t_ha, r.upper_t_ha ?? r.nowcast_t_ha]);
  const x = scaleTime().domain([dates[0]!, dates[dates.length - 1]!]).range([M.left, W - M.right]);
  const y = scaleLinear().domain([Math.min(...vals), Math.max(...vals)]).nice().range([H - M.bottom, M.top]);
  const band =
    runs.map((r, i) => `${i ? "L" : "M"}${x(dates[i]!)},${y(r.upper_t_ha ?? r.nowcast_t_ha)}`).join("") +
    [...runs].reverse().map((r, i) => `L${x(dates[runs.length - 1 - i]!)},${y(r.lower_t_ha ?? r.nowcast_t_ha)}`).join("") + "Z";
  const line = runs.map((r, i) => `${i ? "L" : "M"}${x(dates[i]!)},${y(r.nowcast_t_ha)}`).join("");
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Forecast at each update this season">
      <YAxis y={y} ticks={y.ticks(5)} />
      <path d={band} fill="var(--straw-wash)" />
      <path d={line} fill="none" stroke="var(--ink)" strokeWidth={2} />
      {runs.map((r, i) => (
        <g key={r.run_id}>
          <circle cx={x(dates[i]!)} cy={y(r.nowcast_t_ha)} r={4} fill="var(--ink)">
            <title>{`${longDate(r.as_of)}: ${tha(r.nowcast_t_ha)}`}</title>
          </circle>
          <text x={x(dates[i]!)} y={H - 8} textAnchor="middle">
            {dates[i]!.toLocaleDateString("en-IN", { day: "numeric", month: "short" })}
          </text>
        </g>
      ))}
    </svg>
  );
}

type HistoryProps = {
  yields: YieldPoint[];
  seasonYear: number;
  latestYieldYear: number;
  nowcast: number;
  lower: number | null;
  upper: number | null;
};

/** Official yields, the years not yet published, and this season's forecast. */
export function YieldHistoryChart({ yields, seasonYear, latestYieldYear, nowcast, lower, upper }: HistoryProps) {
  const pts = yields.filter((p) => p.year >= seasonYear - 20);
  const years = [...pts.map((p) => p.year), seasonYear];
  const vals = [...pts.map((p) => p.yield_t_ha), nowcast, lower ?? nowcast, upper ?? nowcast];
  const x = scaleLinear().domain([Math.min(...years) - 0.5, seasonYear + 0.5]).range([M.left, W - M.right]);
  const y = scaleLinear().domain([Math.min(...vals) * 0.9, Math.max(...vals) * 1.05]).nice().range([H - M.bottom, M.top]);
  const line = pts.map((p, i) => `${i ? "L" : "M"}${x(p.year)},${y(p.yield_t_ha)}`).join("");
  const gapStart = latestYieldYear + 0.5;
  const gapEnd = seasonYear - 0.5;
  const xTicks = x.ticks(8).filter((t) => Number.isInteger(t));
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img"
      aria-label={`Official yields to ${latestYieldYear} and the ${seasonYear} forecast`}>
      <defs>
        <pattern id="unpublished" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line y2="6" stroke="#d5dbe3" strokeWidth="2" />
        </pattern>
      </defs>
      <YAxis y={y} ticks={y.ticks(5)} />
      {gapEnd > gapStart && (
        <g>
          <rect x={x(gapStart)} width={x(gapEnd) - x(gapStart)} y={M.top} height={H - M.top - M.bottom} fill="url(#unpublished)" />
          <text x={(x(gapStart) + x(gapEnd)) / 2} y={M.top + 12} textAnchor="middle">not yet published</text>
        </g>
      )}
      <path d={line} fill="none" stroke="var(--ink-soft)" strokeWidth={1.5} />
      {pts.map((p) => (
        <circle key={p.year} cx={x(p.year)} cy={y(p.yield_t_ha)} r={3} fill="var(--sheet)" stroke="var(--ink)" strokeWidth={1.5}>
          <title>{`${p.year}: ${tha(p.yield_t_ha)}`}</title>
        </circle>
      ))}
      {lower != null && upper != null && (
        <rect x={x(seasonYear) - 7} width={14} y={y(upper)} height={y(lower) - y(upper)} rx={3}
          fill="var(--straw-wash)" stroke="var(--straw)" strokeWidth={1.5} />
      )}
      <circle cx={x(seasonYear)} cy={y(nowcast)} r={6} fill="var(--ink)" />
      <g className="axis">
        {xTicks.map((t) => (
          <text key={t} x={x(t)} y={H - 8} textAnchor="middle">{t}</text>
        ))}
      </g>
    </svg>
  );
}
