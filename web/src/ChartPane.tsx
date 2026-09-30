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
import type { ChartPayload, Horizon, Layers } from "./types";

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
}: {
  payload: ChartPayload | null;
  horizon: "m1" | "q1";
  target: Horizon | null;
  parity: number | null;
  layers: Layers;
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
    const confluence = layers.signals ? (payload.signal_markers ?? []).flatMap(m => [
      ...(m.buy >= 3 ? [{ time: asTime(m.time), position: "belowBar" as const, color: "#8fd3ff", shape: "circle" as const, text: `▲${m.buy}` }] : []),
      ...(m.sell >= 3 ? [{ time: asTime(m.time), position: "aboveBar" as const, color: "#8fd3ff", shape: "circle" as const, text: `▼${m.sell}` }] : []),
    ]) : [];
    ref.candle.setMarkers(daily ? [...fills, ...confluence].sort((a, b) => String(a.time).localeCompare(String(b.time))) : []);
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
  }, [payload, layers.ma, layers.trend, layers.signals]);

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
    const path = daily && layers.targets && target?.likely?.path ? target.likely.path : [];
    ref.probable.setData(path.map((point) => ({ time: asTime(point.time), value: point.value })));
    const pathKey = `${payload?.range ?? ""}:${horizon}:${path.at(-1)?.time ?? ""}`;
    if (path.length > 1 && pathFit.current !== pathKey) {
      ref.chart.timeScale().fitContent();
      pathFit.current = pathKey;
    }
    if (layers.targets && target) {
      add(target.base, `${tag} base`, "#e4b15a", LineStyle.Solid);
      add(target.bull, `${tag} high`, "#f0d7a4", LineStyle.Dashed);
      add(target.bear, `${tag} low`, "#ef7d64", LineStyle.Dashed);
    }
    if (daily && layers.trend && target?.likely?.resistance) {
      add(target.likely.resistance, `${tag} resistance`, "#d7a28a", LineStyle.Dashed);
    }
    if (layers.parity && parity && parity > 0) {
      add(parity, "BTC parity", "#b7d18c", LineStyle.Dotted);
    }
  }, [payload, target, parity, layers.targets, layers.trend, horizon, mode]);

  return <div className="chart-canvas" ref={node} />;
}
