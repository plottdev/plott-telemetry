import * as Plot from "@observablehq/plot";
import { count } from "../ui/format";
import { barOptions } from "./barOptions";
import { ChartLegend } from "./ChartLegend";
import { PlotChart } from "./PlotChart";
import { colors, tipTheme } from "./theme";

type Outcome = { label: string; ok: number; error: number; total: number };

export function OutcomeChart({
  title,
  errorLabel,
  rows,
}: {
  title: string;
  errorLabel: string;
  rows: Outcome[];
}) {
  const labels = rows.map(({ label }) => label);
  const max = Math.max(...rows.map(({ total }) => total));

  return (
    <>
      <ChartLegend
        entries={[
          { label: "OK", color: colors.success },
          { label: errorLabel, color: colors.error },
        ]}
      />
      <PlotChart
        title={title}
        description={`Horizontal bars show OK and ${errorLabel.toLowerCase()} counts. Exact counts are in the breakdown table.`}
        options={(width) => ({
          ...barOptions(width, labels, max),
          marks: [
            Plot.barX(rows, {
              x1: 0,
              x2: "ok",
              y: "label",
              fill: colors.success,
              insetTop: 2,
              insetBottom: 2,
            }),
            Plot.barX(rows, {
              x1: "ok",
              x2: (row: Outcome) => row.ok + row.error,
              y: "label",
              fill: colors.error,
              insetTop: 2,
              insetBottom: 2,
            }),
            Plot.tip(
              rows,
              Plot.pointerY({
                ...tipTheme,
                x: "total",
                y: "label",
                title: (row: Outcome) =>
                  `${row.label}\nTotal: ${count(row.total)}\nOK: ${count(row.ok)}\n${errorLabel}: ${count(row.error)}`,
              }),
            ),
          ],
        })}
      />
    </>
  );
}
