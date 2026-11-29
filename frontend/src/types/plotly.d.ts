declare module "plotly.js-cartesian-dist-min" {
  export interface PlotlyHTMLElement extends HTMLDivElement {
    on?: (event: string, cb: (data: { points?: Array<{ x?: unknown; y?: unknown; customdata?: unknown; pointIndex?: number }> }) => void) => void;
    removeAllListeners?: (event: string) => void;
  }

  export interface PlotlyAPI {
    react: (
      root: HTMLElement,
      data: Array<Record<string, unknown>>,
      layout?: Record<string, unknown>,
      config?: Record<string, unknown>,
    ) => Promise<PlotlyHTMLElement>;
    purge: (root: HTMLElement) => void;
    toImage: (
      root: HTMLElement,
      opts: { format: "png" | "svg" | "jpeg" | "webp"; width?: number; height?: number; scale?: number },
    ) => Promise<string>;
    Plots: {
      resize: (root: HTMLElement) => void;
    };
  }

  const Plotly: PlotlyAPI;
  export default Plotly;
}
