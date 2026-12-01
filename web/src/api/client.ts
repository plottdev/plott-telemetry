import createClient from "openapi-fetch";
import type { paths } from "./generated";

export const api = createClient<paths>({
  baseUrl: import.meta.env.VITE_API_BASE_URL ?? "",
  credentials: "include",
});

export class ApiError extends Error {
  constructor(readonly status: number) {
    super(`Request failed (${status})`);
    this.name = "ApiError";
  }
}

export function requireData<T>({
  data,
  response,
}: {
  data?: T;
  response: Response;
}): T {
  if (!response.ok || data === undefined) {
    throw new ApiError(response.status);
  }
  return data;
}
