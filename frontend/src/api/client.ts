// Typed access to the KrishiCast API. Types come from the backend's OpenAPI schema
// (`npm run gen:api`), so a renamed field breaks the build instead of the page.
import { useQuery } from "@tanstack/react-query";
import type { FeatureCollection, Geometry } from "geojson";
import type { components } from "./schema";

type Schemas = components["schemas"];
export type Run = Schemas["RunOut"];
export type Crop = Schemas["CropOut"];
export type ForecastMap = Schemas["ForecastMap"];
export type ForecastRow = Schemas["ForecastRow"];
export type ForecastDetail = Schemas["ForecastDetail"];
export type Driver = Schemas["Driver"];
export type YieldPoint = Schemas["YieldPoint"];
export type RunPoint = Schemas["RunPoint"];
export type Accuracy = Schemas["Accuracy"];
export type Meta = Schemas["Meta"];
export type DistrictProps = { district_id: string; name: string; state: string };
export type DistrictShapes = FeatureCollection<Geometry, DistrictProps>;

// Empty in development (Vite proxies /api); the API's URL in production builds.
const BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function getJson<T>(path: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`);
  } catch {
    throw new ApiError(0, "The forecast server can't be reached. Check that it is running.");
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: string } | null;
    throw new ApiError(res.status, body?.detail ?? `Request failed (${res.status})`);
  }
  return (await res.json()) as T;
}

const enc = encodeURIComponent;

export const useMeta = () => useQuery({ queryKey: ["meta"], queryFn: () => getJson<Meta>("/api/v1/meta") });

export const useCrops = () =>
  useQuery({ queryKey: ["crops"], queryFn: () => getJson<Crop[]>("/api/v1/crops") });

export const useForecasts = (crop: string) =>
  useQuery({
    queryKey: ["forecasts", crop],
    queryFn: () => getJson<ForecastMap>(`/api/v1/forecasts/${enc(crop)}`),
    retry: (n, err) => !(err instanceof ApiError && err.status === 404) && n < 2,
  });

export const useForecastDetail = (crop: string, districtId: string) =>
  useQuery({
    queryKey: ["forecast", crop, districtId],
    queryFn: () => getJson<ForecastDetail>(`/api/v1/forecasts/${enc(crop)}/${enc(districtId)}`),
    retry: (n, err) => !(err instanceof ApiError && err.status === 404) && n < 2,
  });

export const useDistrictShapes = () =>
  useQuery({
    queryKey: ["shapes"],
    queryFn: () => getJson<DistrictShapes>("/api/v1/districts/geojson"),
    staleTime: Infinity, // boundaries don't change while the page is open
  });

export const useYields = (districtId: string, crop: string) =>
  useQuery({
    queryKey: ["yields", districtId, crop],
    queryFn: () =>
      getJson<YieldPoint[]>(`/api/v1/districts/${enc(districtId)}/yields?crop=${enc(crop)}`),
  });

export const useAccuracy = () =>
  useQuery({ queryKey: ["accuracy"], queryFn: () => getJson<Accuracy>("/api/v1/accuracy") });
