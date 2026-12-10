import { endLabels } from "../pages/AccuracyPage";
import { BINS, changeColor, COLORS } from "./colors";
import { pct, seasonLabel, signed, signedPct, titleCase } from "./format";
import { observedShare, seasonMonths } from "./season";
import { waterfallDomain, waterfallSteps } from "./waterfall";

describe("format", () => {
  it("uses a true minus sign and never shows -0", () => {
    expect(signed(-1.404)).toBe("−1.40");
    expect(signed(0.932)).toBe("+0.93");
    expect(signed(-0.001)).toBe("0.00");
    expect(signedPct(-6.5, 1)).toBe("−6.5%");
    expect(pct(-0.004, 1)).toBe("−0.4%");
    expect(pct(0.133, 1)).toBe("13.3%");
  });

  it("title-cases state names, keeping small words lower case", () => {
    expect(titleCase("JAMMU AND KASHMIR")).toBe("Jammu and Kashmir");
    expect(titleCase("PUNJAB")).toBe("Punjab");
  });

  it("labels rabi seasons across two years", () => {
    expect(seasonLabel(2026, [11, 12, 1, 2, 3])).toBe("2026–27");
    expect(seasonLabel(2026, [6, 7, 8, 9, 10])).toBe("2026");
  });
});

describe("season strip", () => {
  it("places rabi months in the right years and fills up to the weather date", () => {
    const ms = seasonMonths(2026, [11, 12, 1, 2, 3], "2026-12-01");
    expect(ms.map((m) => [m.month, m.year])).toEqual([[11, 2026], [12, 2026], [1, 2027], [2, 2027], [3, 2027]]);
    expect(ms[0]!.observed).toBe(1);
    expect(ms[1]!.observed).toBeCloseTo(1 / 31);
    expect(ms[2]!.observed).toBe(0);
    expect(observedShare(ms)).toBeCloseTo(31 / 151, 2);
  });

  it("is complete once the weather passes the last month", () => {
    expect(observedShare(seasonMonths(2026, [6, 7, 8, 9, 10], "2026-12-01"))).toBe(1);
  });
});

describe("map colours", () => {
  it("bins changes and marks missing districts", () => {
    expect(changeColor(-20)).toBe(BINS[0].color);
    expect(changeColor(0)).toBe(BINS[3].color);
    expect(changeColor(2.99)).toBe(BINS[3].color);
    expect(changeColor(40)).toBe(BINS[6].color);
    expect(changeColor(undefined)).toBe(COLORS.noData);
    expect(BINS.map((b): string => b.color)).not.toContain(COLORS.noData);
  });
});

describe("waterfall", () => {
  const drivers = [
    { driver: "Recent yield history", detail: "", impact_t_ha: -1.404 },
    { driver: "Usual adjustment for this crop", detail: "", impact_t_ha: 0.932 },
    { driver: "Other smaller effects", detail: "", impact_t_ha: 0.424 },
  ];

  it("walks from the trend to the forecast", () => {
    const steps = waterfallSteps(4.838, drivers);
    expect(steps[0]!.start).toBeCloseTo(4.838);
    expect(steps[1]!.start).toBeCloseTo(steps[0]!.end);
    expect(steps[2]!.end).toBeCloseTo(4.79, 3);
  });

  it("spans every step, padded", () => {
    const [lo, hi] = waterfallDomain(4.838, waterfallSteps(4.838, drivers));
    expect(lo).toBeLessThan(4.838 - 1.404);
    expect(hi).toBeGreaterThan(4.838);
  });
});

describe("accuracy chart labels", () => {
  it("never overlap", () => {
    const rows = ["a", "b", "c"].map((crop, i) => ({ method: "all", fraction: 1, crop, skill_vs_trend: 0.1 + i * 0.001, n: 1 }));
    const ys = endLabels(rows, (v) => 300 - v * 1000).map((l) => l.y);
    for (let i = 1; i < ys.length; i++) expect(ys[i]! - ys[i - 1]!).toBeGreaterThanOrEqual(14);
  });
});
