import { useQuery } from "@tanstack/react-query";
import { useSearch } from "@tanstack/react-router";
import { ingestHealth } from "../api/queries";
import { DailyChart } from "../components/charts/DailyChart";
import { colors } from "../components/charts/theme";
import { DataTable } from "../components/ui/DataTable";
import { count } from "../components/ui/format";
import { KpiCard } from "../components/ui/KpiCard";
import { Panel } from "../components/ui/Panel";
import { EmptyState } from "../components/ui/QueryStates";
import { StatsPage } from "../components/ui/StatsPage";

const outcomes = [
  { key: "accepted", label: "Accepted", color: colors.success },
  { key: "rejected", label: "Rejected", color: colors.error, dash: "5 3" },
] as const;

export function Ingest() {
  const { days } = useSearch({ from: "__root__" });
  const query = useQuery(ingestHealth(days));

  return (
    <StatsPage
      title="Ingest Health"
      subtitle="Intake by UTC day. Rejection counts include whole batches and individual events. A batch sent again is counted apart."
      query={query}
    >
      {(data) => (
        <>
          <dl className="kpi-grid">
            <KpiCard label="Accepted Events" value={data.accepted_events} />
            <KpiCard label="Rejected Events" value={data.rejected_events} />
            <KpiCard label="Rejection Rate" value={data.rejection_rate} rate />
            <KpiCard label="Duplicate Batches" value={data.duplicate_batches} />
            <KpiCard label="Late Batches" value={data.late_batches} />
            <KpiCard
              label="Sessions Missing Batches"
              value={data.sessions_with_missing_batches}
            />
          </dl>
          <Panel
            title="Daily Accepted vs Rejected"
            subtitle="Counts by day in UTC"
          >
            {data.daily.length &&
            (data.accepted_events || data.rejected_events) ? (
              <DailyChart
                title="Daily accepted vs rejected"
                description="Accepted and rejected counts by UTC day."
                rows={data.daily}
                series={outcomes}
              />
            ) : (
              <EmptyState message="No accepted or rejected data for this period." />
            )}
          </Panel>
          <Panel title="Rejection Reasons">
            {data.reasons.length ? (
              <DataTable
                label="Rejection reasons"
                rows={data.reasons}
                rowKey={(row) => row.reason}
                columns={[
                  { label: "Reason", cell: (row) => <code>{row.reason}</code> },
                  {
                    label: "Count",
                    numeric: true,
                    cell: (row) => count(row.count),
                  },
                ]}
              />
            ) : (
              <p className="supporting-text">
                No rejections recorded for this period.
              </p>
            )}
          </Panel>
        </>
      )}
    </StatsPage>
  );
}
