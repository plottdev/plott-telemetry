import { useQuery } from "@tanstack/react-query";
import { useSearch } from "@tanstack/react-router";
import { tools } from "../api/queries";
import { OutcomeChart } from "../components/charts/OutcomeChart";
import { DataTable } from "../components/ui/DataTable";
import { count, percent } from "../components/ui/format";
import { Panel } from "../components/ui/Panel";
import { EmptyState } from "../components/ui/QueryStates";
import { StatsPage } from "../components/ui/StatsPage";

export function Tools() {
  const { days } = useSearch({ from: "__root__" });
  const query = useQuery(tools(days));

  return (
    <StatsPage
      title="MCP Tools"
      subtitle="Call volume, outcomes, and error codes by tool."
      query={query}
    >
      {(rows) =>
        rows.length ? (
          <>
            <Panel
              title="Top Tools by Calls"
              subtitle="Up to 10 tools, ranked by total calls."
            >
              <OutcomeChart
                title="Top tools by calls"
                errorLabel="Errors"
                rows={rows.slice(0, 10).map((row) => ({
                  label: row.tool,
                  total: row.total_calls,
                  ok: row.ok_calls,
                  error: row.error_calls,
                }))}
              />
            </Panel>
            <div id="tool-breakdown">
              <Panel title="Tool Breakdown">
                <DataTable
                  label="MCP tool breakdown"
                  rows={rows}
                  rowKey={(row) => row.tool}
                  columns={[
                    { label: "Tool", cell: (row) => <code>{row.tool}</code> },
                    {
                      label: "Calls",
                      numeric: true,
                      cell: (row) => count(row.total_calls),
                    },
                    {
                      label: "OK",
                      numeric: true,
                      cell: (row) => count(row.ok_calls),
                    },
                    {
                      label: "Errors",
                      numeric: true,
                      cell: (row) => count(row.error_calls),
                    },
                    {
                      label: "Error rate",
                      numeric: true,
                      cell: (row) => percent(row.error_rate),
                    },
                    {
                      label: "Error codes",
                      cell: (row) =>
                        row.errors.length ? (
                          <ul className="error-codes">
                            {row.errors.map(
                              ({ error_code, count: occurrences }) => (
                                <li key={error_code}>
                                  <code>{error_code}</code> ×{" "}
                                  {count(occurrences)}
                                </li>
                              ),
                            )}
                          </ul>
                        ) : (
                          <>
                            <span aria-hidden="true">—</span>
                            <span className="sr-only">
                              No reported error codes
                            </span>
                          </>
                        ),
                    },
                  ]}
                />
              </Panel>
            </div>
          </>
        ) : (
          <Panel title="Tool Usage">
            <EmptyState message="No MCP tool calls for this period." />
          </Panel>
        )
      }
    </StatsPage>
  );
}
