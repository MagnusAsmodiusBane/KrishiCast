import { scaleLinear } from "d3-scale";
import type { Driver } from "../api/client";
import { signed, tha } from "../lib/format";
import { waterfallDomain, waterfallSteps } from "../lib/waterfall";

// Plain-words notes for drivers whose detail would otherwise be empty.
const HELP: Record<string, string> = {
  "Usual adjustment for this crop": "How far forecasts for this crop typically sit from the trend line",
  Soil: "Clay, sand, organic carbon and pH of the district's soils",
  Location: "Regional effects the other inputs don't capture",
  "Area sown": "Size of the crop's growing area in the latest published year",
};

type Props = { trend: number; nowcast: number; drivers: Driver[] };

/** From the trend to the forecast, one row per reason. Rows add up exactly. */
export function Waterfall({ trend, nowcast, drivers }: Props) {
  const steps = waterfallSteps(trend, drivers);
  const x = scaleLinear().domain(waterfallDomain(trend, steps)).range([0, 100]);
  const span = (a: number, b: number) => ({ left: `${x(Math.min(a, b))}%`, width: `${Math.max(Math.abs(x(b) - x(a)), 0.6)}%` });
  // The axis doesn't start at zero, so the trend and forecast are markers, not bars.
  const marker = (v: number) => ({ left: `calc(${x(v)}% - 2px)`, width: "4px" });
  return (
    <div className="waterfall" role="table" aria-label="Reasons for the forecast, in tonnes per hectare">
      <div className="label endpoint" role="cell">Long-run trend</div>
      <div className="bar" role="presentation"><span className="base" style={marker(trend)} /></div>
      <div className="num endpoint" role="cell">{trend.toFixed(2)}</div>
      {steps.map((s) => (
        <Row key={`${s.driver}-${s.start}`} label={s.driver} detail={s.detail || HELP[s.driver] || ""} value={signed(s.impact_t_ha)}>
          <span className={s.impact_t_ha >= 0 ? "pos" : "neg"} style={span(s.start, s.end)} />
        </Row>
      ))}
      <div className="label endpoint" role="cell">Forecast</div>
      <div className="bar" role="presentation"><span className="total" style={marker(nowcast)} /></div>
      <div className="num endpoint" role="cell">{nowcast.toFixed(2)}</div>
      <span className="visually-hidden">Forecast {tha(nowcast)}</span>
    </div>
  );
}

function Row({ label, detail, value, children }: { label: string; detail: string; value: string; children: React.ReactNode }) {
  return (
    <>
      <div className="label" role="cell">
        <span>{label}</span>
        {detail && <small>{detail}</small>}
      </div>
      <div className="bar" role="presentation">{children}</div>
      <div className="num" role="cell">{value}</div>
    </>
  );
}
