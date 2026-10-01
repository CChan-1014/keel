import type { Grade, Odds, SwingGrade } from "./types";

/** Colour of a signal by its measured odds. Brighter = historically more likely to work. */
const BUY: Record<Grade, string> = { high: "#5fe07f", good: "#a8dc86", fair: "#7fa069", low: "#56704c" };
const SELL: Record<Grade, string> = { high: "#ff5a3c", good: "#f08a6c", fair: "#c0705a", low: "#8a5446" };
export const SWING_COLOR: Record<SwingGrade, string> = { strong_bull: "#5fe07f", bull: "#a8dc86", neutral: "#c9b27a", bear: "#f08a6c", strong_bear: "#ff5a3c" };
export const SWING_WORD: Record<SwingGrade, string> = { strong_bull: "Strong bullish", bull: "Bullish", neutral: "Neutral", bear: "Bearish", strong_bear: "Strong bearish" };
export const SWING_SIZE: Record<SwingGrade, number> = { strong_bull: 2.0, bull: 1.5, neutral: 1.0, bear: 1.5, strong_bear: 2.0 };
export const GRADE_LABEL: Record<Grade, string> = { high: "High odds", good: "Good odds", fair: "Fair odds", low: "Low odds" };
export const GRADE_SIZE: Record<Grade, number> = { high: 2.0, good: 1.6, fair: 1.25, low: 1.0 };

export function oddsColor(side: "buy" | "sell" | "BUY" | "SELL", grade?: Grade | null): string {
  const g = grade ?? "fair";
  return (side === "buy" || side === "BUY" ? BUY : SELL)[g];
}

export function oddsText(o?: Odds | null): string {
  return o ? `${Math.round(o.p * 100)}%` : "—";
}

export function OddsChip({ side, odds }: { side: "buy" | "sell" | "BUY" | "SELL"; odds?: Odds | null }) {
  if (!odds) return null;
  const c = oddsColor(side, odds.grade);
  return <span className={`odds-chip ${odds.grade}`} style={{ borderColor: c, color: c }}
    title={`${GRADE_LABEL[odds.grade]}: ${side.toString().toLowerCase()} signals in ${odds.band} volatility (${odds.ratio.toFixed(2)}× normal) won ${(odds.p * 100).toFixed(1)}% of ${odds.n.toLocaleString()} cases (+2 ATR before −2 ATR, 20 sessions).`}>
    <i style={{ background: c }} />{oddsText(odds)}
  </span>;
}
