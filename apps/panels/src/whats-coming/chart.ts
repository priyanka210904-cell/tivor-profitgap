// One greyscale chart per series (15 §13.2): history (solid), middle (dashed), the range low-high as a hatched band.
// Chart.js 4.4.1 is loaded from cdnjs with SRI by whats-coming.html (03 §9.3). The browser never formats a figure:
// the value axis prints no numbers, and every hover prints the display string code served (model.ts chart().tips).
import { copy } from "../copy.ts";

type ChartData = {
  labels: string[]; history: (number | null)[]; low: (number | null)[]; middle: (number | null)[];
  high: (number | null)[]; tips: Record<"history" | "low" | "middle" | "high", (string | null)[]>;
  floor: { y: number; label: string; display: string } | null; markers: { index: number; label: string }[];
};

const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/** Diagonal hatch in the theme's ink, the range band's fill (U4: pattern, not colour). */
function hatch(): CanvasPattern | string {
  const c = document.createElement("canvas");
  c.width = c.height = 8;
  const g = c.getContext("2d");
  if (!g) return css("--hatch-soft");
  g.strokeStyle = css("--hatch-ink");
  g.lineWidth = 1;
  g.beginPath();
  g.moveTo(0, 8); g.lineTo(8, 0);
  g.stroke();
  return g.createPattern(c, "repeat") ?? css("--hatch-soft");
}

/** Draw into `canvas`; returns false when Chart.js did not load (the list below the chart stays either way). */
export function drawChart(canvas: HTMLCanvasElement, data: ChartData, label: string): boolean {
  const Chart = (globalThis as { Chart?: any }).Chart;
  if (!Chart) return false;
  const ink = css("--series-line"), keys = ["history", "middle", "low", "high"] as const;
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", label);
  const extra: any[] = [];
  const tipOf: ((i: number) => string | null)[] = [];      // hovers for the floor and markers: served words only
  if (data.floor) {
    const f = data.floor;
    extra.push({ label: f.label, data: data.labels.map(() => f.y), borderColor: css("--ink-2"),
                 backgroundColor: css("--ink-2"), borderDash: [2, 3], borderWidth: 1.5, pointRadius: 0 });
    tipOf.push(() => f.display);
  }
  if (data.markers.length) {
    const at = (i: number) => data.history[i] ?? data.middle[i];
    extra.push({ label: copy.eventsUsed, data: data.labels.map((_, i) => data.markers.some((m) => m.index === i) ? at(i) : null),
                 showLine: false, pointStyle: "triangle", pointRadius: 6, borderColor: ink, backgroundColor: css("--surface") });
    tipOf.push((i) => data.markers.filter((m) => m.index === i).map((m) => m.label).join("; ") || null);
  }
  new Chart(canvas, {
    type: "line",
    data: {
      labels: data.labels,
      datasets: [
        { label: copy.history, data: data.history, borderColor: ink, backgroundColor: ink, borderWidth: 2, pointRadius: 2,
          pointBackgroundColor: ink },
        { label: copy.range.middle, data: data.middle, borderColor: ink, backgroundColor: css("--surface"), borderDash: [5, 4],
          borderWidth: 2, pointRadius: 2,
          pointStyle: "rectRot", pointBackgroundColor: css("--surface") },
        { label: copy.range.low, data: data.low, borderColor: css("--line-mid"), backgroundColor: css("--line-mid"), borderWidth: 1,
          pointRadius: 0 },
        { label: `${copy.range.low}–${copy.range.high}`, data: data.high, borderColor: css("--line-mid"), borderWidth: 1,
          pointRadius: 0, fill: "-1", backgroundColor: hatch() },
        ...extra,
      ],
    },
    options: {
      animation: false, responsive: true, maintainAspectRatio: false, spanGaps: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        x: { grid: { color: css("--chart-grid") }, ticks: { color: css("--chart-axis") } },
        y: { grid: { color: css("--chart-grid") }, ticks: { display: false }, border: { display: false } },
      },
      plugins: {
        colors: { enabled: false },          // never Chart.js's own palette (U4)
        legend: { labels: { color: css("--ink-2"), filter: (item: { datasetIndex: number }) => item.datasetIndex !== 2 } },
        tooltip: { callbacks: { label: (ctx: { datasetIndex: number; dataIndex: number; dataset: { label: string } }) => {
          const tip = ctx.datasetIndex < keys.length ? data.tips[keys[ctx.datasetIndex]]?.[ctx.dataIndex]
            : tipOf[ctx.datasetIndex - keys.length]?.(ctx.dataIndex);
          return tip ? `${ctx.dataset.label}: ${tip}` : "";
        } } },
      },
    },
  });
  return true;
}
