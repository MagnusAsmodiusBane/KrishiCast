import type { ReactNode } from "react";
import { ApiError } from "../api/client";

export function Loading({ label }: { label: string }) {
  return (
    <div className="skeleton" role="status" aria-live="polite">
      <span className="visually-hidden">{label}</span>
    </div>
  );
}

export function Problem({ error, notFound }: { error: unknown; notFound?: ReactNode }) {
  if (error instanceof ApiError && error.status === 404 && notFound) {
    return <div className="state">{notFound}</div>;
  }
  const message = error instanceof Error ? error.message : "Something went wrong.";
  return (
    <div className="state" role="alert">
      <h1>The forecasts couldn't be loaded</h1>
      <p>{message}</p>
    </div>
  );
}
