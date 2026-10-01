import { DIAL_LABEL } from "./dial";
import { pct, px } from "./format";
import { GRADE_LABEL, oddsColor, SWING_COLOR, SWING_WORD } from "./odds";
import type { Dashboard, DialName, SwingGrade, SwingHorizon } from "./types";

type Model = NonNullable<Dashboard["model"]>;
const DIR: Record<SwingGrade, number> = { strong_bull: 2, bull: 1, neutral: 0, bear: -1, strong_bear: -2 };

function Tile({ k, v, sub, color, title }: { k: string; v: string; sub?: string; color?: string; title?: string }) {
  return <div className="brief-tile" title={title} style={color ? { borderTopColor: color } : undefined}>
    <p className="k">{k}</p>
    <p className="brief-v" style={color ? { color } : undefined}>{v}</p>
    {sub && <p className="fine">{sub}</p>}
  </div>;
}

const stanceSub = (h?: SwingHorizon) => (h ? `up ${Math.round(h.up * 100)}% at this reading vs ${Math.round(h.base_up * 100)}% normally` : "waiting on history");

/** The headline uses only what passed an advance test: the weekly and monthly swing stances. */
export function Briefing({ model, dial, mark, symbol }: { model: Model; dial: DialName; mark: number; symbol: string }) {
  const tape = model.signals;
  const d = tape?.dial?.[dial];
  const w = model.swing_stance?.horizons.weekly, m = model.swing_stance?.horizons.monthly;
  const total = (w ? DIR[w.grade] : 0) + (m ? DIR[m.grade] * 1.5 : 0);
  const headGrade: SwingGrade = total >= 2.5 ? "strong_bull" : total >= 1 ? "bull" : total <= -2.5 ? "strong_bear" : total <= -1 ? "bear" : "neutral";
  const mixed = !!(w && m && DIR[w.grade] * DIR[m.grade] < 0);
  const head = mixed ? "Mixed: week and month disagree" : headGrade === "neutral" ? "No edge either way" : `Leaning ${headGrade.includes("bull") ? "bullish" : "bearish"}${headGrade.startsWith("strong") ? " (strong)" : ""}`;
  const color = mixed ? SWING_COLOR.neutral : SWING_COLOR[headGrade];
  const st = model.swing?.status;
  const one = (model.forecasts ?? []).find((f) => f.sessions === 21);
  const next = (model.event_impact?.upcoming ?? []).find((e) => e.impact && e.days >= 0) ?? model.event_impact?.upcoming?.[0];
  const soon = next && next.days <= 5 && next.impact;
  const o = model.oracle;
  const sigLive = !!(d && d.state !== "neutral" && !tape?.blocked);

  return <section className="briefing" aria-label={`${symbol} briefing`}>
    <div className="brief-lead" style={{ borderLeftColor: color }}>
      <p className="k">Briefing · from the tested swing stances</p>
      <p className="brief-head" style={{ color }}>{head}</p>
      <p className="fine">
        Next week {w ? SWING_WORD[w.grade].toLowerCase() : "—"}, next month {m ? SWING_WORD[m.grade].toLowerCase() : "—"}.
        {sigLive ? ` Daily signals say ${d!.state}${d!.odds ? ` (${GRADE_LABEL[d!.odds.grade].toLowerCase()}, ${Math.round(d!.odds.p * 100)}%)` : ""}.` : " No daily signal."}
        {o ? ` Fortune teller ${o.bias}.` : ""}
        {st ? ` Chart trend: ${st.vs_ema50?.above ? "above" : "below"} the 50-day${st.vs_sma200 ? `, ${st.vs_sma200.above ? "above" : "below"} the 200-day` : ""}.` : ""}
        {soon ? ` ${next!.title} ${next!.days === 0 ? "today" : next!.days === 1 ? "tomorrow" : `in ${next!.days} days`} typically moves ${symbol} ±${(next!.impact!.median_abs * 100).toFixed(1)}%.` : ""}
      </p>
      <p className="fine brief-trust">Only the swing stances and the volatility odds passed tests on stocks never used to build them. Daily signals, the fortune teller and the chart trend did not, so they are context, not votes.</p>
    </div>
    <div className="brief-tiles">
      <Tile k="Next week" v={w ? SWING_WORD[w.grade] : "—"} sub={stanceSub(w)} color={w ? SWING_COLOR[w.grade] : undefined} />
      <Tile k="Next month" v={m ? SWING_WORD[m.grade] : "—"} sub={stanceSub(m)} color={m ? SWING_COLOR[m.grade] : undefined} />
      <Tile k={`Daily signal · ${DIAL_LABEL[dial]}`} v={tape?.blocked ? "Paused" : d?.state === "buy" ? "BUY" : d?.state === "sell" ? "SELL" : "None"}
        color={sigLive && d!.odds ? oddsColor(d!.state as "buy" | "sell", d!.odds.grade) : undefined}
        sub={sigLive && d!.odds ? `${GRADE_LABEL[d!.odds.grade]}: ${Math.round(d!.odds.p * 100)}% in this volatility` : tape ? `${tape.dial.counts.sells} sell · ${tape.dial.counts.buys} buy, last ${tape.dial.counts.fresh_sessions} days` : undefined} />
      <Tile k="1-month range" v={one?.low != null && one?.high != null ? `${px(one.low, 0)} – ${px(one.high, 0)}` : "—"}
        sub={one?.low != null && one?.high != null && mark ? `${pct(one.low / mark - 1, 0)} / ${pct(one.high / mark - 1, 0)}` : undefined}
        title="80% range from past forecast errors. See Outlook for the volatility-based alternative." />
      <Tile k="Next event" v={next ? (next.days === 0 ? "Today" : next.days === 1 ? "Tomorrow" : `In ${next.days} days`) : "None soon"}
        sub={next ? `${next.title}${next.impact ? ` · typically ±${(next.impact.median_abs * 100).toFixed(1)}%` : ""}` : undefined} />
    </div>
  </section>;
}
