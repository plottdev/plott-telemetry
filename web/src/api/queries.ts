import { queryOptions } from "@tanstack/react-query";
import { api, requireData } from "./client";

export const authMe = () =>
  queryOptions({
    queryKey: ["auth", "me"],
    queryFn: async ({ signal }) => {
      const result = await api.GET("/v1/auth/me", { signal });
      return result.response.status === 401 ? null : requireData(result);
    },
    retry: false,
  });

export const overview = (days: number) =>
  queryOptions({
    queryKey: ["stats", "overview", days],
    queryFn: async ({ signal }) =>
      requireData(
        await api.GET("/v1/stats/overview", {
          params: { query: { days } },
          signal,
        }),
      ),
  });

export const tools = (days: number) =>
  queryOptions({
    queryKey: ["stats", "tools", days],
    queryFn: async ({ signal }) =>
      requireData(
        await api.GET("/v1/stats/tools", {
          params: { query: { days } },
          signal,
        }),
      ),
  });

export const commands = (days: number) =>
  queryOptions({
    queryKey: ["stats", "commands", days],
    queryFn: async ({ signal }) =>
      requireData(
        await api.GET("/v1/stats/commands", {
          params: { query: { days } },
          signal,
        }),
      ),
  });

export const environment = (days: number) =>
  queryOptions({
    queryKey: ["stats", "environment", days],
    queryFn: async ({ signal }) =>
      requireData(
        await api.GET("/v1/stats/environment", {
          params: { query: { days } },
          signal,
        }),
      ),
  });

export const ingestHealth = (days: number) =>
  queryOptions({
    queryKey: ["stats", "ingest-health", days],
    queryFn: async ({ signal }) =>
      requireData(
        await api.GET("/v1/stats/ingest-health", {
          params: { query: { days } },
          signal,
        }),
      ),
  });
