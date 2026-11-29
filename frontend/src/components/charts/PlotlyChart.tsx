import { useEffect, useRef, useState } from "react";
import { Download } from "lucide-react";
import Plotly, { type PlotlyHTMLElement } from "plotly.js-cartesian-dist-min";
import { Button } from "@/components/common/Button";
import { Card } from "@/components/common/Card";

export interface PlotlyChartProps {
  title: string;
  subtitle?: string;
  data: Array<Record<string, unknown>>;
  layout?: Record<string, unknown>;
  height?: number;
  dark: boolean;
  empty?: boolean;
  emptyMessage?: string;
  exportFilename?: string;
  onPointClick?: (point: { x?: unknown; y?: unknown; customdata?: unknown; pointIndex?: number }) => void;
  className?: string;
  testId?: string;
}

export function PlotlyChart({
  title,
  subtitle,
  data,
  layout,
  height = 300,
  dark,
  empty = false,
  emptyMessage = "No data available for the active filters.",
  exportFilename,
  onPointClick,
  className,
  testId,
}: PlotlyChartProps) {
  const containerRef = useRef<PlotlyHTMLElement | null>(null);
  const [exporting, setExporting] = useState(false);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || empty) return;

    const fg = dark ? "#e2e8f0" : "#0f172a";
    const muted = dark ? "#94a3b8" : "#475569";
    const grid = dark ? "#1e293b" : "#e2e8f0";

    const mergedLayout: Record<string, unknown> = {
      paper_bgcolor: "rgba(0,0,0,0)",
      plot_bgcolor: "rgba(0,0,0,0)",
      font: { color: fg, size: 11, family: "Inter, system-ui, -apple-system, sans-serif" },
      margin: { t: 18, r: 18, b: 44, l: 52 },
      legend: { orientation: "h", y: 1.14, font: { color: muted } },
      xaxis: { gridcolor: grid, zerolinecolor: grid, tickfont: { color: muted } },
      yaxis: { gridcolor: grid, zerolinecolor: grid, tickfont: { color: muted } },
      ...layout,
    };

    // Merge nested xaxis/yaxis grid colors when caller overrides axis props.
    if (layout?.xaxis && typeof layout.xaxis === "object") {
      mergedLayout.xaxis = {
        gridcolor: grid,
        zerolinecolor: grid,
        tickfont: { color: muted },
        ...(layout.xaxis as Record<string, unknown>),
      };
    }
    if (layout?.yaxis && typeof layout.yaxis === "object") {
      mergedLayout.yaxis = {
        gridcolor: grid,
        zerolinecolor: grid,
        tickfont: { color: muted },
        ...(layout.yaxis as Record<string, unknown>),
      };
    }

    let cancelled = false;
    void Plotly.react(el, data, mergedLayout, {
      responsive: true,
      displaylogo: false,
      modeBarButtonsToRemove: ["sendDataToCloud", "lasso2d", "select2d"],
    })
      .then(() => {
        if (cancelled) return;
        el.removeAllListeners?.("plotly_click");
        if (onPointClick && el.on) {
          el.on("plotly_click", (evt) => {
            const pt = evt.points?.[0];
            if (pt) onPointClick(pt);
          });
        }
      })
      .catch(() => {
        // Safe fallback in headless/jsdom environments without full SVG/Canvas layout.
      });

    const ro =
      typeof ResizeObserver !== "undefined"
        ? new ResizeObserver(() => {
            try {
              Plotly.Plots.resize(el);
            } catch {
              // Ignore resize errors when unmounting.
            }
          })
        : null;
    ro?.observe(el);

    return () => {
      cancelled = true;
      ro?.disconnect();
      el.removeAllListeners?.("plotly_click");
    };
  }, [data, layout, dark, empty, onPointClick]);

  useEffect(() => {
    const el = containerRef.current;
    return () => {
      if (el) {
        try {
          Plotly.purge(el);
        } catch {
          // Ignore purge errors in test environments.
        }
      }
    };
  }, []);

  async function handleExportPng() {
    const el = containerRef.current;
    if (!el || empty) return;
    setExporting(true);
    try {
      const dataUrl = await Plotly.toImage(el, {
        format: "png",
        width: 1200,
        height: Math.max(540, height * 2),
        scale: 2,
      });
      const a = document.createElement("a");
      a.href = dataUrl;
      a.download = `${exportFilename ?? title.toLowerCase().replace(/[^a-z0-9]+/g, "_")}.png`;
      document.body.appendChild(a);
      a.click();
      a.remove();
    } finally {
      setExporting(false);
    }
  }

  return (
    <Card className={className} data-testid={testId} data-theme={dark ? "dark" : "light"}>
      <div className="mb-2 flex items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold">{title}</h3>
          {subtitle && <p className="text-xs text-muted-foreground">{subtitle}</p>}
        </div>
        {!empty && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => void handleExportPng()}
            disabled={exporting}
            title={`Export ${title} as PNG`}
            aria-label={`Export ${title} as PNG`}
          >
            <Download className="h-3.5 w-3.5" />
            PNG
          </Button>
        )}
      </div>
      {empty ? (
        <div
          className="flex items-center justify-center rounded-md border border-dashed border-border text-xs text-muted-foreground"
          style={{ height }}
        >
          {emptyMessage}
        </div>
      ) : (
        <div ref={containerRef} style={{ width: "100%", height }} />
      )}
    </Card>
  );
}
