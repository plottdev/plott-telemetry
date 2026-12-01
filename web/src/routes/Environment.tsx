import { useQuery } from "@tanstack/react-query";
import { useSearch } from "@tanstack/react-router";
import { environment } from "../api/queries";
import { DistributionChart } from "../components/charts/DistributionChart";
import { Panel } from "../components/ui/Panel";
import { EmptyState } from "../components/ui/QueryStates";
import { StatsPage } from "../components/ui/StatsPage";

export function Environment() {
  const { days } = useSearch({ from: "__root__" });
  const query = useQuery(environment(days));

  return (
    <StatsPage
      title="Environment"
      subtitle="Where Plott runs. An install can appear in more than one group."
      query={query}
    >
      {(data) =>
        Object.values(data).some((rows) => rows.length) ? (
          <div className="environment-grid">
            <DistributionChart
              title="Plott Versions"
              rows={data.plott_versions}
              limit={10}
            />
            <DistributionChart title="MCP Clients" rows={data.mcp_clients} />
            <DistributionChart title="Operating Systems" rows={data.os} />
            <DistributionChart title="CPU Architecture" rows={data.arch} />
            <DistributionChart
              title="Node.js Versions (major.minor)"
              rows={data.node_versions}
              limit={10}
            />
            <DistributionChart
              title="CI vs Local"
              rows={data.ci.map((row) => ({
                ...row,
                value: row.value ? "CI" : "Local",
              }))}
            />
          </div>
        ) : (
          <Panel title="Environment Breakdown">
            <EmptyState message="No environment data for this period." />
          </Panel>
        )
      }
    </StatsPage>
  );
}
