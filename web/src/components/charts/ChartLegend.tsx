export function ChartLegend({
  entries,
}: {
  entries: readonly { label: string; color: string }[];
}) {
  return (
    <ul className="chart-legend" aria-label="Chart legend">
      {entries.map(({ label, color }) => (
        <li key={label}>
          <span aria-hidden="true" style={{ backgroundColor: color }} />
          {label}
        </li>
      ))}
    </ul>
  );
}
