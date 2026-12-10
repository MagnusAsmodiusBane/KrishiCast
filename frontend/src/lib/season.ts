// The season strip: the crop's months, filled up to the date the weather runs to.

export type SeasonMonth = {
  month: number; // 1-12
  year: number;
  days: number;
  observed: number; // share of the month with observed weather, 0-1
};

const daysIn = (year: number, month: number) => new Date(year, month, 0).getDate();

/** Months in growing order with how much of each is observed by `asOf`. */
export function seasonMonths(seasonYear: number, months: number[], asOf: string): SeasonMonth[] {
  const sowing = months[0] ?? 1;
  const cut = new Date(`${asOf}T00:00:00`);
  return months.map((month) => {
    const year = seasonYear + (month < sowing ? 1 : 0);
    const days = daysIn(year, month);
    const start = new Date(year, month - 1, 1);
    const end = new Date(year, month - 1, days);
    let observed = 0;
    if (cut >= end) observed = 1;
    else if (cut >= start) observed = cut.getDate() / days;
    return { month, year, days, observed };
  });
}

/** Share of the season's days that are observed (0-1). */
export function observedShare(ms: SeasonMonth[]): number {
  const total = ms.reduce((a, m) => a + m.days, 0);
  return total ? ms.reduce((a, m) => a + m.days * m.observed, 0) / total : 0;
}
