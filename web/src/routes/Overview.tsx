import { useQuery } from "@tanstack/react-query";
import { Link, useSearch } from "@tanstack/react-router";
import type { components } from "../api/generated";
import { overview, sessions, tools } from "../api/queries";
import { DailyChart } from "../components/charts/DailyChart";
import { colors } from "../components/charts/theme";
import { DataTable } from "../components/ui/DataTable";
import { count } from "../components/ui/format";
import { KpiCard } from "../components/ui/KpiCard";
import { Panel } from "../components/ui/Panel";
import { EmptyState } from "../components/ui/QueryStates";
import { QueryContent, StatsPage } from "../components/ui/StatsPage";
import type { Days } from "./period";

type Totals = components["schemas"]["UsageTotals"];

// The third key is the connected count shown under the active one.
const metrics: [keyof Totals, string, (keyof Totals)?][] = [
  ["active_installs", "Active Installs", "installs"],
  ["active_sessions", "Active Sessions", "sessions"],
  ["mcp_tool_calls", "MCP Tool Calls"],
  ["mcp_error_rate", "MCP Error Rate"],
  ["cli_commands", "CLI Commands"],
];

const activity = [
  { key: "mcp_calls", label: "MCP calls", color: colors.primary },
  { key: "mcp_errors", label: "MCP errors", color: colors.error, dash: "5 3" },
  {
    key: "active_installs",
    label: "Active installs",
    color: colors.neutral,
    dash: "2 4",
  },
] as const;

export function Overview() {
  const { days } = useSearch({ from: "__root__" });
  const query = useQuery(overview(days));

  return (
    <StatsPage
      title="Overview"
      subtitle="Installation and usage trends for Plott."
      query={query}
    >
      {({ current, previous, daily }) => (
        <>
          <dl className="kpi-grid">
            {metrics.map(([key, label, connected]) => (
              <KpiCard
                key={key}
                label={label}
                value={current[key]}
                previous={previous[key]}
                connected={connected && current[connected]}
                rate={key === "mcp_error_rate"}
              />
            ))}
          </dl>
          {current.installs ? (
            <>
              <div className="overview-grid">
                <Panel title="Daily Activity" subtitle="Counts by day in UTC">
                  {daily.length ? (
                    <DailyChart
                      title="Daily activity"
                      description="MCP calls, MCP errors, and active installs by UTC day."
                      rows={daily}
                      series={activity}
                    />
                  ) : (
                    <EmptyState />
                  )}
                </Panel>
                <ToolHighlights days={days} />
              </div>
              <SessionsByClient days={days} />
            </>
          ) : (
            <Panel title="Daily Activity">
              <EmptyState />
            </Panel>
          )}
        </>
      )}
    </StatsPage>
  );
}

function SessionsByClient({ days }: { days: Days }) {
  const query = useQuery(sessions(days));

  return (
    <Panel
      title="Sessions by Client"
      subtitle="Active sessions ran at least one MCP tool or CLI command."
    >
      <QueryContent query={query}>
        {(rows) => (
          <DataTable
            label="Sessions by client"
            rows={rows}
            rowKey={(row) => row.mcp_client ?? ""}
            columns={[
              {
                label: "MCP client",
                cell: (row) =>
                  row.mcp_client ? <code>{row.mcp_client}</code> : "CLI",
              },
              {
                label: "Connected",
                numeric: true,
                cell: (row) => count(row.connected_sessions),
              },
              {
                label: "Active",
                numeric: true,
                cell: (row) => count(row.active_sessions),
              },
              {
                label: "Ended",
                numeric: true,
                cell: (row) => count(row.ended_sessions),
              },
              {
                label: "Top end reasons",
                cell: (row) =>
                  row.end_reasons.length ? (
                    row.end_reasons
                      .slice(0, 3)
                      .map(
                        ({ reason, sessions }) =>
                          `${reason} × ${count(sessions)}`,
                      )
                      .join(", ")
                  ) : (
                    <>
                      <span aria-hidden="true">—</span>
                      <span className="sr-only">No reported end reasons</span>
                    </>
                  ),
              },
            ]}
          />
        )}
      </QueryContent>
    </Panel>
  );
}

function ToolHighlights({ days }: { days: Days }) {
  const query = useQuery(tools(days));

  return (
    <div className="highlights">
      <QueryContent query={query}>
        {(rows) => {
          const mostErrors = rows
            .filter(({ error_calls }) => error_calls > 0)
            .sort((a, b) => b.error_calls - a.error_calls)
            .slice(0, 3);

          return (
            <>
              <Panel title="Top MCP Tools">
                {rows.length ? (
                  <dl className="highlight-list">
                    {rows.slice(0, 3).map(({ tool, total_calls }) => (
                      <div key={tool}>
                        <dt>
                          <code>{tool}</code>
                        </dt>
                        <dd>{count(total_calls)} calls</dd>
                      </div>
                    ))}
                  </dl>
                ) : (
                  <p className="supporting-text">No MCP calls this period.</p>
                )}
                <Link className="panel-link" to="/tools" search={{ days }}>
                  View tool usage <span aria-hidden="true">→</span>
                </Link>
              </Panel>
              <Panel title="MCP Error Highlights">
                {mostErrors.length ? (
                  <dl className="highlight-list">
                    {mostErrors.map(({ tool, error_calls }) => (
                      <div key={tool}>
                        <dt>
                          <code>{tool}</code>
                        </dt>
                        <dd>
                          {count(error_calls)}{" "}
                          {error_calls === 1 ? "error" : "errors"}
                        </dd>
                      </div>
                    ))}
                  </dl>
                ) : (
                  <p className="supporting-text">No MCP errors this period.</p>
                )}
                <Link
                  className="panel-link"
                  to="/tools"
                  search={{ days }}
                  hash="tool-breakdown"
                >
                  View error codes <span aria-hidden="true">→</span>
                </Link>
              </Panel>
            </>
          );
        }}
      </QueryContent>
    </div>
  );
}
