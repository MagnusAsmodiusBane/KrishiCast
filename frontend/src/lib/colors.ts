// Colours for "change vs trend" on the map. Fixed bins rather than a continuous
// ramp: a reader can match a district to a legend swatch, and small changes that are
// inside the model's noise all look the same (neutral).

export const COLORS = {
  ink: "#1B2A4A",
  paper: "#F3F5F7",
  straw: "#C9A227",
  laterite: "#A23B2A",
  paddy: "#2E7D4F",
  silt: "#8A8F98",
  noData: "#DDE1E6",
};

export const BINS = [
  { max: -15, color: "#8E2F22", label: "15% or more below" },
  { max: -8, color: "#C0573F", label: "8–15% below" },
  { max: -3, color: "#E3A08C", label: "3–8% below" },
  { max: 3, color: "#ECE4C6", label: "Within 3%" },
  { max: 8, color: "#9CC9A6", label: "3–8% above" },
  { max: 15, color: "#4E9A66", label: "8–15% above" },
  { max: Infinity, color: "#1F6440", label: "15% or more above" },
] as const;

export function changeColor(pctChange: number | undefined): string {
  if (pctChange == null || Number.isNaN(pctChange)) return COLORS.noData;
  for (const b of BINS) if (pctChange < b.max) return b.color;
  return BINS[BINS.length - 1]!.color;
}
