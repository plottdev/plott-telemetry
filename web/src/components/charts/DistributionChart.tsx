import * as Plot from "@observablehq/plot";
import type { components } from "../../api/generated";
import { DataTable } from "../ui/DataTable";
import { count } from "../ui/format";
import { Panel } from "../ui/Panel";
import { EmptyState } from "../ui/QueryStates";
import { barOptions } from "./barOptions";
import { PlotChart } from "./PlotChart";
import { colors, tipTheme } from "./theme";

type Bucket = components["schemas"]["EnvironmentBucket_str_"];

export function DistributionChart({
  title,
  rows,
  limit,
}: {
  title: string;
  rows: Bucket[];
  limit?: number;
}) {
  const shown = rows.slice(0, limit ?? rows.length);
  const subtitle =
    shown.length < rows.length
      ? `Top ${limit} by unique installs. All groups are in the data table.`
      : "Unique installs by group";

  return (
    <Panel title={title} subtitle={subtitle}>
      {rows.length ? (
        <>
          <PlotChart
            title={title}
            description="Horizontal bars show unique installs. The data table includes install and event counts."
            options={(width) => ({
              ...barOptions(
                width,
                shown.map(({ value }) => value),
                Math.max(
                  ...shown.map(({ unique_installs }) => unique_installs),
                ),
              ),
              marks: [
                Plot.barX(shown, {
                  x: "unique_installs",
                  y: "value",
                  fill: colors.primary,
                  insetTop: 2,
                  insetBottom: 2,
                }),
                Plot.tip(
                  shown,
                  Plot.pointerY({
                    ...tipTheme,
                    x: "unique_installs",
                    y: "value",
                    title: (row: Bucket) =>
                      `${row.value}\nUnique installs: ${count(row.unique_installs)}\nEvents: ${count(row.event_count)}`,
                  }),
                ),
              ],
            })}
          />
          <details className="chart-data">
            <summary>
              View data<span className="sr-only"> for {title}</span>
            </summary>
            <DataTable
              label={title}
              rows={rows}
              rowKey={(row) => row.value}
              columns={[
                { label: "Group", cell: (row) => row.value },
                {
                  label: "Unique installs",
                  cell: (row) => count(row.unique_installs),
                  numeric: true,
                },
                {
                  label: "Events",
                  cell: (row) => count(row.event_count),
                  numeric: true,
                },
              ]}
            />
          </details>
        </>
      ) : (
        <EmptyState message="No values reported for this period." />
      )}
    </Panel>
  );
}
