import * as Plot from "@observablehq/plot";
import { DataTable } from "../ui/DataTable";
import { count, countTick, utcDate } from "../ui/format";
import { ChartLegend } from "./ChartLegend";
import { PlotChart } from "./PlotChart";
import { tipTheme } from "./theme";

type Series<Key extends string> = {
  key: Key;
  label: string;
  color: string;
  dash?: string;
};

export function DailyChart<Key extends string>({
  title,
  description,
  rows,
  series,
}: {
  title: string;
  description: string;
  rows: ({ day: string } & Record<Key, number>)[];
  series: readonly [Series<Key>, ...Series<Key>[]];
}) {
  const dates = rows.map((row) => ({
    ...row,
    date: new Date(`${row.day}T00:00:00Z`),
  }));
  const [first] = series;
  const max = Math.max(
    1,
    ...rows.flatMap((row) => series.map(({ key }) => row[key])),
  );

  return (
    <>
      <ChartLegend entries={series} />
      <PlotChart
        title={title}
        description={description}
        options={(width) => ({
          height: width < 500 ? 238 : 312,
          marginLeft: 44,
          marginRight: 30,
          x: {
            type: "utc",
            inset: 5,
            label: null,
            ticks:
              dates.length === 1
                ? dates.map(({ date }) => date)
                : width < 500
                  ? 4
                  : 7,
            tickFormat: "%b %d",
          },
          y: {
            label: null,
            domain: [0, max],
            nice: true,
            grid: true,
            ticks: Math.min(max, 5),
            tickFormat: countTick,
          },
          marks: [
            Plot.areaY(dates, {
              x: "date",
              y: first.key,
              fill: first.color,
              fillOpacity: 0.13,
            }),
            ...series.map(({ key, color, dash }) =>
              Plot.lineY(dates, {
                x: "date",
                y: key,
                stroke: color,
                strokeDasharray: dash,
                strokeWidth: 2,
              }),
            ),
            ...series.map(({ key, color }, index) =>
              dates.length === 1
                ? Plot.dot(dates, {
                    x: "date",
                    y: key,
                    stroke: color,
                    fill: index === 0 ? color : "var(--surface)",
                    r: 4 + 2 * index,
                  })
                : null,
            ),
            Plot.ruleX(
              dates,
              Plot.pointerX({
                x: "date",
                stroke: "var(--muted)",
                strokeOpacity: 0.65,
              }),
            ),
            Plot.tip(
              dates,
              Plot.pointerX({
                ...tipTheme,
                x: "date",
                frameAnchor: "middle",
                title: (row: (typeof dates)[number]) =>
                  [
                    utcDate(row.date),
                    ...series.map(
                      ({ key, label }) => `${label}: ${count(row[key])}`,
                    ),
                  ].join("\n"),
              }),
            ),
          ],
        })}
      />
      <details className="chart-data">
        <summary>View daily data</summary>
        <DataTable
          label={title}
          rows={dates}
          rowKey={(row) => row.day}
          columns={[
            { label: "Date (UTC)", cell: (row) => utcDate(row.date) },
            ...series.map(({ label, key }) => ({
              label,
              cell: (row: (typeof dates)[number]) => count(row[key]),
              numeric: true,
            })),
          ]}
        />
      </details>
    </>
  );
}
