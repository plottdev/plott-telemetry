import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { ApiError } from "../../api/client";
import { ErrorBanner, LoadingSkeleton } from "./QueryStates";

export function QueryContent<T>({
  query,
  children,
}: {
  query: UseQueryResult<T>;
  children: (data: T) => ReactNode;
}) {
  if (query.isPending) return <LoadingSkeleton />;
  if (query.isError) {
    if (query.error instanceof ApiError && query.error.status === 401)
      return null;

    return (
      <ErrorBanner
        message="Could not load analytics for this period."
        retry={() => void query.refetch()}
      />
    );
  }
  return children(query.data);
}

export function StatsPage<T>({
  title,
  subtitle,
  query,
  children,
}: {
  title: string;
  subtitle: string;
  query: UseQueryResult<T>;
  children: (data: T) => ReactNode;
}) {
  return (
    <div className="stats-page">
      <div className="page-heading">
        <h1>{title}</h1>
        <p>{subtitle}</p>
      </div>
      <QueryContent query={query}>{children}</QueryContent>
    </div>
  );
}
