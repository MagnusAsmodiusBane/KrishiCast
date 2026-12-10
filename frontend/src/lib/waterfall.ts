import type { Driver } from "../api/client";

export type Step = Driver & { start: number; end: number };

/** Cumulative steps from the trend to the forecast, one per driver. */
export function waterfallSteps(trend: number, drivers: Driver[]): Step[] {
  let at = trend;
  return drivers.map((d) => {
    const step = { ...d, start: at, end: at + d.impact_t_ha };
    at = step.end;
    return step;
  });
}

/** Axis bounds covering every step plus the trend and forecast, padded 8%. */
export function waterfallDomain(trend: number, steps: Step[]): [number, number] {
  const xs = [trend, ...steps.flatMap((s) => [s.start, s.end])];
  const lo = Math.min(...xs);
  const hi = Math.max(...xs);
  const pad = Math.max((hi - lo) * 0.08, 0.05);
  return [lo - pad, hi + pad];
}
