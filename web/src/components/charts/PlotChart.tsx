import * as Plot from "@observablehq/plot";
import { useEffect, useRef } from "react";
import { plotTheme } from "./theme";

export function PlotChart({
  title,
  description,
  options,
}: {
  title: string;
  description: string;
  options: (width: number) => Plot.PlotOptions;
}) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const container = ref.current;
    if (!container) return;
    let width = 0;

    const draw = () => {
      const nextWidth = container.clientWidth || 640;
      if (width === nextWidth) return;

      width = nextWidth;
      const chart = Plot.plot({ ...plotTheme, ...options(width), width });
      chart.setAttribute("aria-hidden", "true");
      container.replaceChildren(chart);
    };

    draw();
    const observer =
      typeof ResizeObserver === "undefined"
        ? undefined
        : new ResizeObserver(draw);
    observer?.observe(container);
    return () => {
      observer?.disconnect();
      container.replaceChildren();
    };
  }, [options]);

  return (
    <div
      ref={ref}
      className="plot-chart"
      role="img"
      aria-label={`${title}. ${description}`}
    />
  );
}
