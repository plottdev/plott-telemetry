import type { PlotOptions } from "@observablehq/plot";
import { countTick } from "../ui/format";

export function barOptions(
  width: number,
  labels: string[],
  max: number,
): PlotOptions {
  const longest = Math.max(...labels.map((label) => label.length));
  const marginLeft = Math.min(7 * longest + 15, Math.round(width * 0.43));
  const labelLimit = Math.max(4, Math.floor((marginLeft - 15) / 7));

  return {
    height: Math.max(108, labels.length * 30 + 42),
    marginLeft,
    x: {
      label: null,
      domain: [0, Math.max(1, max)],
      nice: true,
      grid: true,
      ticks: Math.min(max || 1, width < 420 ? 4 : 7),
      tickFormat: countTick,
    },
    y: {
      domain: labels,
      label: null,
      tickSize: 0,
      tickFormat: (label: string) =>
        label.length > labelLimit
          ? `${label.slice(0, labelLimit - 1)}…`
          : label,
    },
  };
}
