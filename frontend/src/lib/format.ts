export const CROP_NAMES: Record<string, string> = {
  rice: "Rice",
  wheat: "Wheat",
  maize: "Maize",
  cotton: "Cotton",
  soybean: "Soybean",
  groundnut: "Groundnut",
};

export const cropName = (crop: string) => CROP_NAMES[crop] ?? crop;

/** Yield in tonnes per hectare: "4.79 t/ha". */
export const tha = (v: number | null | undefined, digits = 2) =>
  v == null || Number.isNaN(v) ? "–" : `${v.toFixed(digits)} t/ha`;

/** Signed change: "+0.93", "−1.40" (true minus sign for readability). */
export const signed = (v: number, digits = 2) => {
  const s = Math.abs(v).toFixed(digits);
  if (Number(s) === 0) return (0).toFixed(digits);
  return `${v < 0 ? "−" : "+"}${s}`;
};

/** Hectares with Indian digit grouping: "2,44,700 ha". */
export const hectares = (v: number | null | undefined) =>
  v == null || Number.isNaN(v) ? "–" : `${Math.round(v).toLocaleString("en-IN")} ha`;

export const pct = (v: number | null | undefined, digits = 0) => {
  if (v == null || Number.isNaN(v)) return "–";
  const s = (Math.abs(v) * 100).toFixed(digits);
  return `${v < 0 && Number(s) !== 0 ? "−" : ""}${s}%`;
};

export const signedPct = (v: number, digits = 0) => `${signed(v, digits)}%`;

/** "PUNJAB" / "JAMMU AND KASHMIR" -> "Punjab" / "Jammu and Kashmir". */
export const titleCase = (s: string) =>
  s
    .toLowerCase()
    .split(" ")
    .map((w, i) => (i > 0 && ["and", "of", "the"].includes(w) ? w : w.charAt(0).toUpperCase() + w.slice(1)))
    .join(" ");

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export const monthName = (m: number) => MONTHS[(m - 1 + 12) % 12] ?? "";

export const longDate = (iso: string) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" });

/** Season label: rabi crops span two calendar years ("2026–27"). */
export const seasonLabel = (seasonYear: number, months: number[]) =>
  months.length && months[months.length - 1]! < months[0]! ? `${seasonYear}–${String(seasonYear + 1).slice(2)}` : `${seasonYear}`;
