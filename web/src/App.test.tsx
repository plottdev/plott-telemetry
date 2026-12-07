import "@testing-library/jest-dom/vitest";
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { components, paths } from "./api/generated";
import { createAppQueryClient } from "./api/queries";
import { createAppRouter } from "./routes/router";

const fetchRequest = vi.hoisted(() => {
  const mock = vi.fn<(request: Request) => Promise<Response>>();
  vi.stubGlobal("fetch", mock);
  vi.stubEnv("VITE_API_BASE_URL", "https://telemetry.example.test");
  return mock;
});

type Schema = components["schemas"];
type StatsResponses = {
  [Path in Extract<
    keyof paths,
    `/v1/stats/${string}`
  >]: paths[Path]["get"]["responses"][200]["content"]["application/json"];
};

const zero: Schema["UsageTotals"] = {
  installs: 0,
  active_installs: 0,
  sessions: 0,
  active_sessions: 0,
  cli_commands: 0,
  mcp_tool_calls: 0,
  mcp_error_calls: 0,
  mcp_error_rate: 0,
};
const day = "2026-12-01";
const emptyEnvironment: Schema["Environment"] = {
  plott_versions: [],
  mcp_clients: [],
  os: [],
  arch: [],
  node_versions: [],
  ci: [],
};
const emptyStats: StatsResponses = {
  "/v1/stats/overview": {
    current: zero,
    previous: zero,
    daily: [
      {
        day,
        installs: 0,
        active_installs: 0,
        sessions: 0,
        active_sessions: 0,
        cli_commands: 0,
        mcp_calls: 0,
        mcp_errors: 0,
      },
    ],
  },
  "/v1/stats/tools": [],
  "/v1/stats/commands": [],
  "/v1/stats/sessions": [],
  "/v1/stats/environment": emptyEnvironment,
  "/v1/stats/ingest-health": {
    accepted_events: 0,
    rejected_events: 0,
    rejection_rate: 0,
    duplicate_batches: 0,
    late_batches: 0,
    sessions_with_missing_batches: 0,
    daily: [{ day, accepted: 0, rejected: 0 }],
    reasons: [],
  },
};

const bucket = { unique_installs: 12, event_count: 63 };
const populatedStats: StatsResponses = {
  "/v1/stats/overview": {
    current: {
      installs: 15,
      active_installs: 12,
      sessions: 16,
      active_sessions: 11,
      cli_commands: 4,
      mcp_tool_calls: 20,
      mcp_error_calls: 2,
      mcp_error_rate: 0.1,
    },
    previous: {
      installs: 10,
      active_installs: 9,
      sessions: 15,
      active_sessions: 13,
      cli_commands: 2,
      mcp_tool_calls: 10,
      mcp_error_calls: 2,
      mcp_error_rate: 0.2,
    },
    daily: [
      {
        day,
        installs: 15,
        active_installs: 12,
        sessions: 16,
        active_sessions: 11,
        cli_commands: 4,
        mcp_calls: 20,
        mcp_errors: 2,
      },
    ],
  },
  "/v1/stats/tools": [
    {
      tool: "batch_design",
      total_calls: 18,
      ok_calls: 16,
      error_calls: 2,
      error_rate: 2 / 18,
      errors: [{ error_code: "batch_rejected", count: 2 }],
    },
    {
      tool: "read_guide",
      total_calls: 2,
      ok_calls: 2,
      error_calls: 0,
      error_rate: 0,
      errors: [],
    },
  ],
  "/v1/stats/commands": [
    {
      command: "export",
      total_runs: 4,
      ok_runs: 3,
      error_runs: 1,
      success_rate: 0.75,
    },
  ],
  "/v1/stats/sessions": [
    {
      mcp_client: "codex",
      connected_sessions: 13,
      active_sessions: 9,
      ended_sessions: 7,
      end_reasons: [
        { reason: "stdin", sessions: 5 },
        { reason: "sigterm", sessions: 2 },
      ],
    },
    {
      mcp_client: null,
      connected_sessions: 3,
      active_sessions: 2,
      ended_sessions: 0,
      end_reasons: [],
    },
  ],
  "/v1/stats/environment": {
    plott_versions: [{ value: "0.2.1", ...bucket }],
    mcp_clients: [{ value: "codex", ...bucket }],
    os: [{ value: "darwin", ...bucket }],
    arch: [{ value: "arm64", ...bucket }],
    node_versions: [{ value: "24.22", ...bucket }],
    ci: [
      { value: false, ...bucket },
      { value: true, unique_installs: 2, event_count: 4 },
    ],
  },
  "/v1/stats/ingest-health": {
    accepted_events: 18,
    rejected_events: 2,
    rejection_rate: 0.1,
    duplicate_batches: 7,
    late_batches: 3,
    sessions_with_missing_batches: 1,
    daily: [{ day, accepted: 18, rejected: 2 }],
    reasons: [
      { reason: "too_large", count: 1 },
      { reason: "invalid_tool", count: 1 },
    ],
  },
};

let stats: StatsResponses;
let statsStatus: number;
let authenticated: boolean;

beforeEach(() => {
  authenticated = false;
  stats = emptyStats;
  statsStatus = 200;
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
    if (Object.hasOwn(stats, path) && request.method === "GET") {
      return authenticated && statsStatus === 200
        ? Response.json(stats[path as keyof typeof stats])
        : new Response(null, { status: authenticated ? statsStatus : 401 });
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
  const queryClient = createAppQueryClient();
  queryClient.setDefaultOptions({ queries: { retry: false } });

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
    queryClient.setQueryData(
      ["stats", "tools", 90],
      populatedStats["/v1/stats/tools"],
    );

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

describe("analytics views", () => {
  beforeEach(() => {
    authenticated = true;
    stats = populatedStats;
  });

  it("compares overview periods and plots a single UTC day", async () => {
    open("/?days=14");

    const chart = await screen.findByRole("img", { name: /^Daily activity/ });
    expect(chart.querySelectorAll("circle")).toHaveLength(3);
    const installs = screen.getByText("Active Installs", { selector: "dt" });
    expect(installs.parentElement).toHaveTextContent("12");
    expect(installs.parentElement).toHaveTextContent("+3");
    expect(installs.parentElement).toHaveTextContent("of 15 connected");
    expect(screen.getByText("-10 pp")).toBeVisible();
    const active = screen.getByText("Active Sessions", { selector: "dt" });
    expect(active.parentElement).toHaveTextContent("11");
    expect(active.parentElement).toHaveTextContent("-2");
    expect(active.parentElement).toHaveTextContent("of 16 connected");
    const clients = await screen.findByRole("table", {
      name: "Sessions by client",
    });
    const [, codex, cli] = within(clients).getAllByRole("row");
    expect(codex).toHaveTextContent("codex1397stdin × 5, sigterm × 2");
    expect(cli).toHaveTextContent("CLI320—No reported end reasons");

    fireEvent.click(screen.getByText("View daily data"));
    expect(
      screen.getByRole("table", { name: "Daily activity" }),
    ).toHaveTextContent("Dec 1, 2026");
    expect(
      await screen.findByRole("link", { name: "View tool usage" }),
    ).toHaveAttribute("href", "/tools?days=14");
    expect(
      screen.getByRole("link", { name: "View error codes" }),
    ).toHaveAttribute("href", "/tools?days=14#tool-breakdown");
    expect(screen.getByText("2 errors")).toBeVisible();
  });

  it("stacks tool outcomes and lists pre-sorted error codes and rates", async () => {
    open("/tools");

    const chart = await screen.findByRole("img", {
      name: /^Top tools by calls/,
    });
    expect(chart.querySelector('g[aria-label="bar"] rect')).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "MCP tool breakdown" });
    const rows = within(table).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("batch_design");
    expect(rows[1]).toHaveTextContent("11.11%");
    expect(rows[1]).toHaveTextContent("batch_rejected × 2");
    expect(rows[2]).toHaveTextContent("read_guide");
  });

  it("charts command outcomes and shows the success rate", async () => {
    open("/commands");

    expect(
      await screen.findByRole("img", { name: /^Command runs/ }),
    ).toBeVisible();
    const table = screen.getByRole("table", { name: "CLI command breakdown" });
    expect(
      within(table).getByRole("rowheader", { name: "export" }),
    ).toBeVisible();
    expect(within(table).getByRole("cell", { name: "75%" })).toBeVisible();
  });

  it("charts six environment breakdowns and exposes both measures", async () => {
    open("/environment");

    const versionChart = await screen.findByRole("img", {
      name: /^Plott Versions/,
    });
    expect(versionChart).toHaveTextContent("0.2.1");
    expect(within(screen.getByRole("main")).getAllByRole("img")).toHaveLength(
      6,
    );
    expect(screen.getByRole("img", { name: /^CI vs Local/ })).toHaveTextContent(
      "Local",
    );
    expect(screen.getByRole("img", { name: /^MCP Clients/ })).toHaveTextContent(
      "codex",
    );
    fireEvent.click(screen.getByText("for Plott Versions"));
    const table = screen.getByRole("table", { name: "Plott Versions" });
    expect(within(table).getByRole("cell", { name: "12" })).toBeVisible();
    expect(within(table).getByRole("cell", { name: "63" })).toBeVisible();
  });

  it("shows ingest totals, a single-day chart, and both kinds of rejection reason", async () => {
    open("/ingest");

    expect(
      await screen.findByRole("img", { name: /^Daily accepted vs rejected/ }),
    ).toBeVisible();
    expect(screen.getByText("Accepted Events").parentElement).toHaveTextContent(
      "18",
    );
    expect(screen.getByText("Rejected Events").parentElement).toHaveTextContent(
      "2",
    );
    expect(screen.getByText("10%")).toBeVisible();
    expect(
      screen.getByText("Duplicate Batches").parentElement,
    ).toHaveTextContent("7");
    expect(screen.getByText("Late Batches").parentElement).toHaveTextContent(
      "3",
    );
    expect(
      screen.getByText("Sessions Missing Batches").parentElement,
    ).toHaveTextContent("1");
    const table = screen.getByRole("table", { name: "Rejection reasons" });
    expect(
      within(table).getByRole("rowheader", { name: "too_large" }),
    ).toBeVisible();
    expect(
      within(table).getByRole("rowheader", { name: "invalid_tool" }),
    ).toBeVisible();
  });

  it.each([
    ["/", "No data for this period."],
    ["/tools", "No MCP tool calls for this period."],
    ["/commands", "No CLI command runs for this period."],
    ["/environment", "No environment data for this period."],
    ["/ingest", "No accepted or rejected data for this period."],
  ])("shows an empty state without SVGs for %s", async (path, message) => {
    stats = emptyStats;
    open(path);

    expect(await screen.findByText(message)).toBeVisible();
    expect(screen.getByText("plott-telemetry seed")).toBeVisible();
    expect(within(screen.getByRole("main")).queryByRole("img")).toBeNull();
  });

  it("shows loading before an API error and lets the user retry", async () => {
    statsStatus = 503;
    const fetch = fetchRequest.getMockImplementation();
    let release: () => void = () => {};
    const pending = new Promise<void>((resolve) => {
      release = resolve;
    });
    fetchRequest.mockImplementation(async (request) => {
      if (new URL(request.url).pathname === "/v1/stats/tools") await pending;
      if (!fetch) throw new Error("Missing fetch mock");
      return fetch(request);
    });
    open("/tools");

    expect(await screen.findByText("Loading analytics…")).toBeInTheDocument();
    release();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not load analytics",
    );
    statsStatus = 200;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByRole("table", { name: "MCP tool breakdown" }),
    ).toBeVisible();
  });

  it("clears cached stats and redirects on a stats 401 after dashboard mount", async () => {
    const { router, queryClient } = open("/tools?days=14");
    expect(
      await screen.findByRole("table", { name: "MCP tool breakdown" }),
    ).toBeVisible();

    statsStatus = 401;
    await queryClient.invalidateQueries({ queryKey: ["stats"] });

    expect(
      await screen.findByRole("heading", { name: "Sign in" }),
    ).toBeVisible();
    expect(router.state.location.pathname).toBe("/login");
    expect(router.state.location.search.days).toBe(14);
    expect(queryClient.getQueriesData({ queryKey: ["stats"] })).toHaveLength(0);
  });
});
