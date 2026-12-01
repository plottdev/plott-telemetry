import type { PlotOptions } from "@observablehq/plot";

export const colors = {
  primary: "var(--chart-primary)",
  success: "var(--chart-success)",
  error: "var(--chart-error)",
  neutral: "var(--chart-neutral)",
};

export const plotTheme: PlotOptions = {
  className: "telemetry-plot",
  marginTop: 16,
  marginRight: 20,
  marginBottom: 28,
  style: {
    background: "transparent",
    color: "var(--muted)",
    fontFamily: "var(--font-mono)",
    fontSize: "11px",
    fontVariantNumeric: "tabular-nums",
  },
};

export const tipTheme = {
  fill: "var(--surface)",
  stroke: "var(--control-line)",
  preferredAnchor: "top",
  lineHeight: 1.35,
} as const;
