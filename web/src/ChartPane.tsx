import { GRADE_SIZE, oddsColor, SWING_COLOR, SWING_SIZE } from "./odds";
import { useEffect, useRef } from "react";
import {
  ColorType,
  CrosshairMode,
  LineStyle,
  PriceScaleMode,
  createChart,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type LineWidth,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";
import type { ChartPayload, DialName, Grade, Horizon, Layers, SwingGrade } from "./types";

type Candle = ISeriesApi<"Candlestick">;
type Line = ISeriesApi<"Line">;
type Hist = ISeriesApi<"Histogram">;

type Box = {
  chart: IChartApi;
  candle: Candle;
  volume: Hist;
  ema21: Line;
  sma50: Line;
  sma200: Line;
  regression: Line;
  support: Line;
  resistance: Line;
  probable: Line;
  vwap: Line;
  atrUp: Line;
  atrLo: Line;
  prices: IPriceLine[];
};

const WIDTH: LineWidth = 2;

function asTime(value: string | number): Time {
  return (typeof value === "number" ? (value as UTCTimestamp) : value) as Time;
}

export function ChartPane({
  payload,
  horizon,
  target,
  parity,
  layers,
  dial,
  ranges,
}: {
  payload: ChartPayload | null;
  horizon: "m1" | "q1";
  target: Horizon | null;
  parity: number | null;
  layers: Layers;
  dial: DialName;
  ranges: { label: string; low: number; high: number }[];
}) {
  const node = useRef<HTMLDivElement>(null);
  const box = useRef<Box | null>(null);
  const fitted = useRef<string>("");
  const pathFit = useRef<string>("");
  const mode = payload?.mode ?? "daily";
  const log = payload?.range === "5Y" || payload?.range === "10Y";

  useEffect(() => {
    const el = node.current;
    if (!el) return;
    const chart = createChart(el, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "transparent" },
        textColor: "#b3a894",
        fontFamily: '"IBM Plex Mono", ui-monospace, monospace',
        fontSize: 11,
        attributionLogo: false,
      },
      grid: {
        vertLines: { color: "rgba(228, 196, 150, 0.05)" },
        horzLines: { color: "rgba(228, 196, 150, 0.05)" },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "rgba(228, 177, 90, 0.35)", labelBackgroundColor: "#3a2e1c" },
        horzLine: { color: "rgba(228, 177, 90, 0.35)", labelBackgroundColor: "#3a2e1c" },
      },
      rightPriceScale: {
        borderColor: "rgba(228, 196, 150, 0.16)",
        mode: log ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal,
      },
      timeScale: {
        borderColor: "rgba(228, 196, 150, 0.16)",
        rightOffset: 3,
        timeVisible: mode === "intraday",
        minBarSpacing: 0.02,
      },
      handleScroll: { vertTouchDrag: false },
    });
    const candle = chart.addCandlestickSeries({
      upColor: "#b7d18c",
      downColor: "#ef7d64",
      borderVisible: false,
      wickUpColor: "#b7d18c",
      wickDownColor: "#ef7d64",
    });
    const volume = chart.addHistogramSeries({
      priceScaleId: "vol",
      priceFormat: { type: "volume" },
      priceLineVisible: false,
      lastValueVisible: false,
    });
    chart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.84, bottom: 0 } });
    candle.priceScale().applyOptions({ scaleMargins: { top: 0.06, bottom: 0.16 } });
    const line = (color: string, style: LineStyle = LineStyle.Solid): Line =>
      chart.addLineSeries({
        color,
        lineWidth: WIDTH,
        lineStyle: style,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
    box.current = {
      chart,
      candle,
      volume,
      ema21: line("#79cdd4"),
      sma50: line("rgba(183, 209, 140, 0.85)"),
      sma200: line("rgba(168, 184, 214, 0.9)"),
      regression: line("#f3ead7"),
      support: line("#e4b15a"),
      resistance: line("#d7a28a", LineStyle.Dashed),
      probable: chart.addLineSeries({
        color: "#8fd3ff",
        lineWidth: 3,
        priceLineVisible: false,
        lastValueVisible: true,
        crosshairMarkerVisible: true,
        title: "Historical median",
      }),
      vwap: line("#f0d7a4", LineStyle.Dotted),
      atrUp: chart.addLineSeries({ color: "rgba(143, 211, 255, 0.8)", lineWidth: 2, lineStyle: LineStyle.Dotted, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }),
      atrLo: chart.addLineSeries({ color: "rgba(240, 160, 80, 0.8)", lineWidth: 2, lineStyle: LineStyle.Dotted, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }),
      prices: [],
    };
    fitted.current = "";
    pathFit.current = "";
    let width = el.clientWidth;
    const obs = new ResizeObserver(() => {
      const next = el.clientWidth;
      if (Math.abs(next - width) < 32) return;
      width = next;
      // Fit after lightweight-charts applies its own resize, which keeps the old bar spacing.
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          if (box.current?.chart === chart) chart.timeScale().fitContent();
        });
      });
    });
    obs.observe(el);
    return () => {
      obs.disconnect();
      chart.remove();
      box.current = null;
    };
  }, [mode, log]);

  useEffect(() => {
    const ref = box.current;
    if (!ref || !payload) return;
    const bars = payload.bars.map((bar) => ({
      time: asTime(bar.time),
      open: bar.open,
      high: bar.high,
      low: bar.low,
      close: bar.close,
    }));
    ref.candle.setData(bars);
    ref.volume.setData(
      payload.bars.map((bar) => ({
        time: asTime(bar.time),
        value: bar.volume,
        color: bar.close >= bar.open ? "rgba(183, 209, 140, 0.38)" : "rgba(239, 125, 100, 0.38)",
      })),
    );
    const setLine = (series: Line, points: { time: string | number; value: number }[], on: boolean) => {
      series.setData(on ? points.map((point) => ({ time: asTime(point.time), value: point.value })) : []);
    };
    const daily = payload.mode === "daily";
    setLine(ref.ema21, payload.ema21 ?? [], daily && layers.ma);
    const fills = (payload.markers ?? []).map(m => ({ time: asTime(m.time), position: m.side === "BUY" ? "belowBar" as const : "aboveBar" as const, color: m.side === "BUY" ? "#c5e09a" : "#ef7d64", shape: m.side === "BUY" ? "arrowUp" as const : "arrowDown" as const, text: `${m.engine === "rider" ? "Rider" : "Paper"} ${m.side.toLowerCase()}` }));
    const calls = layers.signals ? (payload.call_markers?.[dial] ?? []).map(m => ({ time: asTime(m.time), position: m.side === "buy" ? "belowBar" as const : "aboveBar" as const, color: oddsColor(m.side, m.grade as Grade), shape: m.side === "buy" ? "arrowUp" as const : "arrowDown" as const, text: m.side === "buy" ? "BUY" : "SELL", size: m.grade ? GRADE_SIZE[m.grade as Grade] : 1.4 })) : [];
    const swingCalls = layers.swing !== "off" ? (payload.call_markers?.[`swing_${layers.swing}`] ?? []).map(m => {
      const g = (m.grade ?? "neutral") as SwingGrade;
      return { time: asTime(m.time), position: m.side === "buy" ? "belowBar" as const : "aboveBar" as const, color: SWING_COLOR[g], shape: "circle" as const,
        text: layers.swing === "weekly" ? "W" : "M", size: SWING_SIZE[g] };
    }) : [];
    const order = (a: { time: Time }, b: { time: Time }) => typeof a.time === "number" && typeof b.time === "number" ? a.time - b.time : String(a.time).localeCompare(String(b.time));
    ref.candle.setMarkers([...(daily && layers.targets ? fills : []), ...calls, ...swingCalls].sort(order));   // old paper-trade arrows ride with the legacy overlays
    setLine(ref.atrUp, payload.atr_band?.upper ?? [], daily && layers.atr);
    setLine(ref.atrLo, payload.atr_band?.lower ?? [], daily && layers.atr);
    setLine(ref.sma50, payload.sma50, daily && layers.ma);
    setLine(ref.sma200, payload.sma200, daily && layers.ma);
    setLine(ref.regression, payload.regression, daily && layers.trend);
    setLine(ref.support, payload.support, daily && layers.trend);
    setLine(ref.resistance, payload.resistance, daily && layers.trend);
    setLine(ref.vwap, payload.vwap, !daily);
    const key = `${payload.range}:${payload.bars.length}:${payload.bars[0]?.time ?? ""}`;
    if (fitted.current !== key) {
      ref.chart.timeScale().fitContent();
      fitted.current = key;
    }
  }, [payload, layers.ma, layers.trend, layers.signals, layers.targets, layers.atr, dial]);

  useEffect(() => {
    const ref = box.current;
    if (!ref) return;
    ref.prices.forEach((line) => ref.candle.removePriceLine(line));
    ref.prices = [];
    const add = (price: number, title: string, color: string, style: LineStyle) => {
      ref.prices.push(
        ref.candle.createPriceLine({
          price,
          title,
          color,
          lineStyle: style,
          lineWidth: 1,
          axisLabelVisible: true,
        }),
      );
    };
    const tag = horizon === "m1" ? "1M" : "1Q";
    const daily = payload?.mode === "daily";
    const path = daily && layers.targets && target?.likely?.path ? target.likely.path : [];   // legacy projection, off by default
    ref.probable.setData(path.map((point) => ({ time: asTime(point.time), value: point.value })));
    const pathKey = `${payload?.range ?? ""}:${horizon}:${path.at(-1)?.time ?? ""}`;
    if (path.length > 1 && pathFit.current !== pathKey) {
      ref.chart.timeScale().fitContent();
      pathFit.current = pathKey;
    }
    // Legacy scenario lines (uncalibrated blend); off by default and only on daily charts.
    if (daily && layers.targets && target) {
      add(target.base, `${tag} base`, "#e4b15a", LineStyle.Solid);
      add(target.bull, `${tag} high`, "#f0d7a4", LineStyle.Dashed);
      add(target.bear, `${tag} low`, "#ef7d64", LineStyle.Dashed);
      if (target.likely?.resistance) add(target.likely.resistance, `${tag} resistance`, "#d7a28a", LineStyle.Dashed);
    }
    // Open gaps: the previous close is a level price often revisits (about as often as any level that far away).
    if (daily && layers.gaps) {
      for (const g of payload?.gap_levels ?? []) add(g.level, `${g.direction === "up" ? "▲" : "▼"} gap fill ${g.size_atr.toFixed(1)} ATR`, g.direction === "up" ? "#79cdd4" : "#e0a050", LineStyle.Dashed);
    }
    // Honest empirical ranges: how far price has typically moved, not where it will go.
    if (daily && layers.range) {
      for (const r of ranges) {
        add(r.high, `${r.label} range high`, "#8fd3ff", LineStyle.Dotted);
        add(r.low, `${r.label} range low`, "#8fd3ff", LineStyle.Dotted);
      }
    }
    if (layers.parity && parity && parity > 0) {
      add(parity, "BTC parity", "#b7d18c", LineStyle.Dotted);
    }
  }, [payload, target, parity, layers.targets, layers.trend, layers.range, layers.gaps, ranges, horizon, mode]);

  return <div className="chart-canvas" ref={node} />;
}
