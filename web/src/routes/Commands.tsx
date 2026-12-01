import { useQuery } from "@tanstack/react-query";
import { useSearch } from "@tanstack/react-router";
import { commands } from "../api/queries";
import { OutcomeChart } from "../components/charts/OutcomeChart";
import { DataTable } from "../components/ui/DataTable";
import { count, percent } from "../components/ui/format";
import { Panel } from "../components/ui/Panel";
import { EmptyState } from "../components/ui/QueryStates";
import { StatsPage } from "../components/ui/StatsPage";

export function Commands() {
  const { days } = useSearch({ from: "__root__" });
  const query = useQuery(commands(days));

  return (
    <StatsPage
      title="CLI Commands"
      subtitle="How often commands run and how often they succeed."
      query={query}
    >
      {(rows) =>
        rows.length ? (
          <>
            <Panel title="Command Runs">
              <OutcomeChart
                title="Command runs"
                errorLabel="Failed"
                rows={rows.map((row) => ({
                  label: row.command,
                  total: row.total_runs,
                  ok: row.ok_runs,
                  error: row.error_runs,
                }))}
              />
            </Panel>
            <Panel title="Command Breakdown">
              <DataTable
                label="CLI command breakdown"
                rows={rows}
                rowKey={(row) => row.command}
                columns={[
                  {
                    label: "Command",
                    cell: (row) => <code>{row.command}</code>,
                  },
                  {
                    label: "Runs",
                    numeric: true,
                    cell: (row) => count(row.total_runs),
                  },
                  {
                    label: "OK",
                    numeric: true,
                    cell: (row) => count(row.ok_runs),
                  },
                  {
                    label: "Failed",
                    numeric: true,
                    cell: (row) => count(row.error_runs),
                  },
                  {
                    label: "Success rate",
                    numeric: true,
                    cell: (row) => percent(row.success_rate),
                  },
                ]}
              />
            </Panel>
          </>
        ) : (
          <Panel title="Command Runs">
            <EmptyState message="No CLI command runs for this period." />
          </Panel>
        )
      }
    </StatsPage>
  );
}
