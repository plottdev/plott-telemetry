import "@testing-library/jest-dom/vitest";
import * as Plot from "@observablehq/plot";
import { render } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { PlotChart } from "./PlotChart";

it("replaces SVGs on resize or update and releases the observer on cleanup", () => {
  const observe = vi.fn();
  const disconnect = vi.fn();
  let notifyResize: () => void = () => {};

  class Observer {
    constructor(callback: () => void) {
      notifyResize = callback;
    }
    observe = observe;
    disconnect = disconnect;
  }

  vi.stubGlobal("ResizeObserver", Observer);
  const options = () => ({ marks: [Plot.dot([[1, 2]])] });

  try {
    const { getByRole, rerender, unmount } = render(
      <PlotChart title="Calls" description="Daily counts." options={options} />,
    );
    const chart = getByRole("img", { name: "Calls. Daily counts." });
    const first = chart.querySelector("svg");
    expect(first).toHaveAttribute("width", "640");
    expect(observe).toHaveBeenCalledWith(chart);

    Object.defineProperty(chart, "clientWidth", { value: 320 });
    notifyResize();
    const resized = chart.querySelector("svg");
    expect(resized).toHaveAttribute("width", "320");
    expect(first?.isConnected).toBe(false);

    notifyResize();
    expect(chart.querySelector("svg")).toBe(resized);

    rerender(
      <PlotChart
        title="Calls"
        description="Daily counts."
        options={() => ({
          marks: [
            Plot.dot([
              [1, 2],
              [3, 4],
            ]),
          ],
        })}
      />,
    );
    expect(resized?.isConnected).toBe(false);
    expect(chart.querySelectorAll("svg")).toHaveLength(1);
    expect(chart.querySelectorAll("circle")).toHaveLength(2);
    expect(disconnect).toHaveBeenCalledTimes(1);

    unmount();
    expect(chart.querySelector("svg")).toBeNull();
    expect(disconnect).toHaveBeenCalledTimes(2);
  } finally {
    vi.unstubAllGlobals();
  }
});
