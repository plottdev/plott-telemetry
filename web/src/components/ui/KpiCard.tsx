import { count, percent } from "./format";

const signed = new Intl.NumberFormat("en-US", {
  signDisplay: "exceptZero",
  maximumFractionDigits: 2,
});

export function KpiCard({
  label,
  value,
  previous,
  connected,
  rate = false,
}: {
  label: string;
  value: number;
  previous?: number;
  connected?: number;
  rate?: boolean;
}) {
  const difference = value - (previous ?? value);
  const delta = rate
    ? `${signed.format(difference * 100)} pp`
    : `${signed.format(difference)}`;

  let tone = "neutral";
  if (difference > 0) tone = rate ? "error" : "primary";
  if (difference < 0 && rate) tone = "success";

  return (
    <div className="kpi-card">
      <dt>{label}</dt>
      <dd className="kpi-value">{rate ? percent(value) : count(value)}</dd>
      {connected !== undefined && (
        <dd className="kpi-context">of {count(connected)} connected</dd>
      )}
      {previous !== undefined && (
        <dd className="kpi-comparison">
          <span className="delta-badge" data-tone={tone}>
            {delta}
          </span>
          <span>vs. prior period</span>
        </dd>
      )}
    </div>
  );
}
