import type { Run } from "../api/client";
import { longDate, monthName, pct } from "../lib/format";
import { observedShare, seasonMonths } from "../lib/season";

type Props = { run: Run; months: number[] };

/** The crop's months, filled with observed weather up to `as_of`; the hatched rest is
 *  completed from past seasons' weather. */
export function SeasonStrip({ run, months }: Props) {
  const ms = seasonMonths(run.season_year, months, run.as_of);
  const share = observedShare(ms);
  const nPast = run.analog_years.length;
  const complete = share >= 0.999;
  return (
    <figure className="season" style={{ margin: 0 }}>
      <div
        className="season-strip"
        role="img"
        aria-label={`${pct(share)} of the season observed, weather to ${longDate(run.as_of)}`}
      >
        {ms.map((m, i) => (
          <div className="season-month" key={`${m.year}-${m.month}`}>
            <div
              className="fill"
              style={{ width: `${m.observed * 100}%`, animationDelay: `${i * 90}ms` }}
            />
            <span className="name">{monthName(m.month)}</span>
          </div>
        ))}
      </div>
      <figcaption className="season-key">
        <span>
          <span className="swatch observed" aria-hidden />
          Observed weather to {longDate(run.as_of)}
        </span>
        {!complete && (
          <span>
            <span className="swatch analog" aria-hidden />
            Rest of the season filled from {nPast} past {nPast === 1 ? "season" : "seasons"}
          </span>
        )}
        {complete && <span>The whole season is observed: this is the final weather-based forecast.</span>}
      </figcaption>
    </figure>
  );
}
