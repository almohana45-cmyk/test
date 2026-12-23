import {
  CandlestickSeries, createChart, HistogramSeries, LineSeries, LineStyle, type IChartApi, type IPriceLine, type ISeriesApi, type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import type { Bar, ChartData, Signal } from "./types";
import { N, num, useT } from "./ui";

const C = { up: "#0aac23", down: "#eb6263", ema9: "#338ced", ema20: "#e76624", vwap: "#00a888", ink: "#9c9c9c", grid: "#24262a" };

/** The axis shows New York wall time: the market's own clock, whatever the phone is set to. */
const nyOffset = (t: number) => {
  const p = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric" })
    .formatToParts(new Date(t * 1000)).reduce<Record<string, number>>((a, x) => ({ ...a, [x.type]: Number(x.value) }), {});
  return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute) / 1000 - Math.floor(t / 60) * 60;
};

export function toFive(bars: Bar[]): Bar[] {
  const out: Bar[] = [];
  for (const b of bars) {
    const t = b.t - (b.t % 300), last = out[out.length - 1];
    if (last && last.t === t) {
      Object.assign(last, { h: Math.max(last.h, b.h), l: Math.min(last.l, b.l), c: b.c, v: last.v + b.v, vwap: b.vwap });
    } else out.push({ ...b, t, ema9: null, ema20: null });
  }
  for (const [k, n] of [["ema9", 9], ["ema20", 20]] as const) {
    let e = 0;
    out.forEach((b, i) => {
      if (i < n) { e += b.c / n; if (i === n - 1) b[k] = e; }
      else { e += (2 / (n + 1)) * (b.c - e); b[k] = e; }
    });
  }
  return out;
}

export default function Chart({ data, signal }: { data: ChartData; signal?: Signal }) {
  const t = useT();
  const box = useRef<HTMLDivElement>(null);
  const ref = useRef<{ chart: IChartApi; s: Record<string, ISeriesApi<any>>; lines: IPriceLine[]; symbol: string } | null>(null);
  const [tf, setTf] = useState<1 | 5>(1);
  const [hover, setHover] = useState<Bar | null>(null);
  const bars = tf === 1 ? data.bars : toFive(data.bars);
  const shown = useRef<Bar[]>(bars);
  shown.current = bars;

  useEffect(() => {
    const chart = createChart(box.current!, {
      autoSize: true, layout: { background: { color: "transparent" }, textColor: C.ink, attributionLogo: true, fontFamily: "inherit" },
      grid: { vertLines: { color: C.grid }, horzLines: { color: C.grid } }, rightPriceScale: { borderColor: C.grid },
      timeScale: { borderColor: C.grid, timeVisible: true, secondsVisible: false }, crosshair: { mode: 0 },
    });
    const line = (color: string) => chart.addSeries(LineSeries, { color, lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
    const s = {
      vol: chart.addSeries(HistogramSeries, { priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false }),
      candle: chart.addSeries(CandlestickSeries, { upColor: C.up, downColor: C.down, wickUpColor: C.up, wickDownColor: C.down, borderVisible: false }),
      ema9: line(C.ema9), ema20: line(C.ema20), vwap: line(C.vwap),
    };
    chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    chart.priceScale("right").applyOptions({ scaleMargins: { top: 0.06, bottom: 0.22 } });
    chart.subscribeCrosshairMove((p) => setHover(p.logical === undefined ? null : shown.current[p.logical] ?? null));
    ref.current = { chart, s, lines: [], symbol: "" };
    return () => { ref.current = null; chart.remove(); };
  }, []);

  useEffect(() => {
    const r = ref.current;
    if (!r) return;
    const off = bars.length ? nyOffset(bars[0].t) : 0;
    const at = (b: Bar) => (b.t + off) as UTCTimestamp;
    r.s.candle.setData(bars.map((b) => ({ time: at(b), open: b.o, high: b.h, low: b.l, close: b.c })));
    r.s.vol.setData(bars.map((b) => ({ time: at(b), value: b.v, color: b.c >= b.o ? "#0aac2355" : "#eb626355" })));
    for (const k of ["ema9", "ema20", "vwap"] as const)
      r.s[k].setData(bars.map((b) => (b[k] ? { time: at(b), value: b[k]! } : { time: at(b) })));
    r.lines.forEach((l) => r.s.candle.removePriceLine(l));
    const p = data.position;
    const levels: [string, number, string][] = p
      ? [["avg_entry", p.entry_price, "#efefef"], ["stop", p.stop, C.down], ["target1", p.target1, C.up], ["target2", p.target2, C.up]]
      : signal ? [["entry", signal.entry_limit, "#efefef"], ["stop", signal.stop, C.down], ["target1", signal.target1, C.up], ["target2", signal.target2, C.up]] : [];
    r.lines = levels.map(([k, price, color]) => r.s.candle.createPriceLine({ price, color, title: t(k), lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true }));
    const key = `${data.symbol}:${tf}`;
    if (r.symbol !== key && bars.length) {
      r.symbol = key;
      r.chart.timeScale().setVisibleLogicalRange({ from: Math.max(-2, bars.length - 90), to: bars.length + 4 });
    }
  }, [data, tf, signal, t]);

  const b = hover ?? bars[bars.length - 1];
  return (
    <div className="chart">
      <div className="chart-head">
        <div className="legend" dir="ltr">
          <i style={{ background: C.ema9 }} />EMA 9 <N>{num(b?.ema9)}</N>
          <i style={{ background: C.ema20 }} />EMA 20 <N>{num(b?.ema20)}</N>
          <i style={{ background: C.vwap }} />VWAP <N>{num(b?.vwap)}</N>
        </div>
        <div className="seg" dir="ltr">{([1, 5] as const).map((x) => <button key={x} aria-pressed={tf === x} onClick={() => setTf(x)}>{x}m</button>)}</div>
      </div>
      {b && <div className="ohlc" dir="ltr"><N>O {num(b.o)}  H {num(b.h)}  L {num(b.l)}  C {num(b.c)}  V {Math.round(b.v).toLocaleString("en-US")}</N></div>}
      <div className="canvas" dir="ltr" ref={box} />
    </div>
  );
}

export function EquityCurve({ points }: { points: { day: string; equity: number }[] }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const chart = createChart(box.current!, {
      autoSize: true, layout: { background: { color: "transparent" }, textColor: C.ink, attributionLogo: true, fontFamily: "inherit" },
      grid: { vertLines: { visible: false }, horzLines: { color: C.grid } }, rightPriceScale: { borderVisible: false }, timeScale: { borderColor: C.grid },
      handleScroll: false, handleScale: false,
    });
    const s = chart.addSeries(LineSeries, { color: C.ema9, lineWidth: 2, priceLineVisible: false });
    s.setData(points.map((p) => ({ time: p.day, value: p.equity })));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [points]);
  return <div className="canvas small" dir="ltr" ref={box} />;
}
