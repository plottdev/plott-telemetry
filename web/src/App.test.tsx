import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createAppRouter } from "./routes/router";

const fetchRequest = vi.hoisted(() => {
  const mock = vi.fn<(request: Request) => Promise<Response>>();
  vi.stubGlobal("fetch", mock);
  vi.stubEnv("VITE_API_BASE_URL", "https://telemetry.example.test");
  return mock;
});

let authenticated: boolean;

beforeEach(() => {
  authenticated = false;
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  fetchRequest.mockImplementation(async (request) => {
    const path = new URL(request.url).pathname;
    expect(request.credentials).toBe("include");

    if (path === "/v1/auth/me" && request.method === "GET") {
      return authenticated
        ? Response.json({ authenticated: true })
        : new Response(null, { status: 401 });
    }
    if (path === "/v1/auth/session" && request.method === "POST") {
      const body = await request.json();
      if (body.token !== "valid-test-token")
        return new Response(null, { status: 401 });
      authenticated = true;
      return Response.json({ authenticated: true });
    }
    if (path === "/v1/auth/session" && request.method === "DELETE") {
      authenticated = false;
      return new Response(null, { status: 204 });
    }
    throw new Error(`Unexpected request ${request.method} ${path}`);
  });
});

afterEach(() => {
  cleanup();
  fetchRequest.mockReset();
  vi.restoreAllMocks();
});

function open(path: string) {
  const router = createAppRouter(
    createMemoryHistory({ initialEntries: [path] }),
  );
  const queryClient = new QueryClient();

  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { router, queryClient };
}

describe("dashboard authentication", () => {
  it("redirects an unauthenticated tab to login with its period", async () => {
    const { router } = open("/tools?days=14");

    expect(
      await screen.findByRole("heading", { name: "Sign in" }),
    ).toBeVisible();
    expect(router.state.location.pathname).toBe("/login");
    expect(router.state.location.search.days).toBe(14);
    expect(screen.queryByRole("heading", { name: "MCP Tools" })).toBeNull();
  });

  it("shows a clear error for a rejected token and redirects on successful login", async () => {
    const { router } = open("/login?days=7");
    const token = await screen.findByLabelText("Admin API token");

    fireEvent.change(token, { target: { value: "invalid-test-token" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Invalid admin API token.",
    );
    expect(router.state.location.pathname).toBe("/login");

    fireEvent.change(token, { target: { value: "valid-test-token" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(
      await screen.findByRole("heading", { name: "Overview" }),
    ).toBeVisible();
    expect(router.state.location.pathname).toBe("/");
    expect(screen.getByRole("combobox", { name: "Period" })).toHaveValue("7");
  });

  it("clears cached analytics after signing out", async () => {
    authenticated = true;
    const { queryClient, router } = open("/ingest?days=90");
    queryClient.setQueryData(["stats", "ingest-health", 90], { cached: true });

    fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));

    expect(
      await screen.findByRole("heading", { name: "Sign in" }),
    ).toBeVisible();
    expect(router.state.location.pathname).toBe("/login");
    expect(router.state.location.search.days).toBe(90);
    expect(authenticated).toBe(false);
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0);
  });
});

describe("dashboard period", () => {
  it("updates the current tab URL and keeps the selected period across tabs", async () => {
    authenticated = true;
    const { router } = open("/tools?days=7");
    const period = await screen.findByRole("combobox", { name: "Period" });

    expect(period).toHaveValue("7");
    fireEvent.change(period, { target: { value: "90" } });

    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/tools");
      expect(router.state.location.search.days).toBe(90);
    });

    fireEvent.click(screen.getByRole("link", { name: "CLI Commands" }));
    expect(
      await screen.findByRole("heading", { name: "CLI Commands" }),
    ).toBeVisible();
    expect(router.state.location.search.days).toBe(90);
    expect(screen.getByRole("combobox", { name: "Period" })).toHaveValue("90");
  });

  it.each(["", "?days=abc", "?days=999"])(
    "defaults the period to 30 days for %j",
    async (search) => {
      authenticated = true;
      open(`/environment${search}`);

      expect(
        await screen.findByRole("combobox", { name: "Period" }),
      ).toHaveValue("30");
    },
  );
});
