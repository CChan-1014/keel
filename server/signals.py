"""Daily buy/sell signal library.

Sixteen textbook signal families behind one contract. Every signal is causal: its value
on bar ``i`` uses bars ``<= i`` only, so appending future bars cannot change history
(tests enforce this). Parameters are the conventional published ones and are NOT fitted
to KEEL's results; changing one changes the experiment, so bump ``RULE_VERSION``.

A *trigger* fires on the first bar a condition becomes true (onset), never on every bar
it stays true. BUY means "a long setup formed at this close"; SELL means "bearish event":
exit or avoid a long. SELL is not an instruction to open a short. Orders fill at the next
open; nothing here places one.

``evidence`` for each signal is produced separately by ``server.research`` and stored in
``validation/signal_evidence.json``; the library itself makes no performance claim.
"""
from dataclasses import dataclass
import math

from .engine import _rsi_series, _sma_series
from .indicators import atr_adx, ema

RULE_VERSION = "signals-1.1"

FAMILIES = ("Trend", "Momentum", "Mean reversion", "Volatility", "Price action")


@dataclass(frozen=True)
class SignalDef:
    id: str
    name: str
    family: str
    buy: str    # one-line definition of the BUY trigger
    sell: str   # one-line definition of the SELL trigger
    ttl: int    # sessions a trigger keeps voting in the conviction score
    hold: int   # sessions a research trade may stay open before a time exit


# --------------------------------------------------------------------------- context

def _macd(closes):
    e12, e26 = ema(closes, 12), ema(closes, 26)
    line = [None if a is None or b is None else a - b for a, b in zip(e12, e26)]
    first = next((i for i, v in enumerate(line) if v is not None), None)
    sig = [None] * len(closes)
    if first is not None:
        for k, v in enumerate(ema(line[first:], 9)):
            sig[first + k] = v
    return line, sig


def _bollinger(closes, n=20, k=2.0):
    mid, up, lo, width = ([None] * len(closes) for _ in range(4))
    for i in range(n - 1, len(closes)):
        w = closes[i - n + 1:i + 1]
        m = sum(w) / n
        sd = math.sqrt(sum((x - m) ** 2 for x in w) / n)
        mid[i], up[i], lo[i] = m, m + k * sd, m - k * sd
        width[i] = 2 * k * sd / m
    return mid, up, lo, width


def _supertrend(bars, atr, mult=3.0):
    n = len(bars)
    trend = [None] * n
    fub = flb = None
    direction = 1
    for i in range(n):
        if atr[i] is None:
            continue
        mid = (bars[i]['high'] + bars[i]['low']) / 2
        ub, lb = mid + mult * atr[i], mid - mult * atr[i]
        if fub is None:
            fub, flb = ub, lb
            direction = 1 if bars[i]['close'] >= mid else -1
        else:
            pc = bars[i - 1]['close']
            fub = ub if (ub < fub or pc > fub) else fub
            flb = lb if (lb > flb or pc < flb) else flb
            if direction == -1:
                direction = 1 if bars[i]['close'] > fub else -1
            else:
                direction = -1 if bars[i]['close'] < flb else 1
        trend[i] = direction
    return trend


class Context:
    """Indicator arrays for one symbol, computed once and shared by all signals."""

    def __init__(self, bars, benchmark_pairs=()):
        self.bars = bars
        self.n = len(bars)
        self.o = [b['open'] for b in bars]
        self.h = [b['high'] for b in bars]
        self.l = [b['low'] for b in bars]
        self.c = [b['close'] for b in bars]
        self.v = [b['volume'] for b in bars]
        self.dates = [b['date'] for b in bars]
        self.ema21, self.ema50 = ema(self.c, 21), ema(self.c, 50)
        self.sma50, self.sma200 = _sma_series(self.c, 50), _sma_series(self.c, 200)
        self.atr, self.adx, self.plus, self.minus = atr_adx(bars)
        self.atr10 = atr_adx(bars, 10)[0]
        self.rsi14, self.rsi2 = _rsi_series(self.c), _rsi_series(self.c, 2)
        self.macd, self.macd_sig = _macd(self.c)
        self.bb_mid, self.bb_up, self.bb_lo, self.bb_width = _bollinger(self.c)
        self.supertrend = _supertrend(bars, self.atr10)
        self.ibs = [(b['close'] - b['low']) / (b['high'] - b['low']) if b['high'] > b['low'] else 0.5 for b in bars]
        self.relvol = [None] * self.n
        for i in range(20, self.n):
            avg = sum(self.v[i - 20:i]) / 20
            self.relvol[i] = self.v[i] / avg if avg else None
        bm = dict(benchmark_pairs)
        self.rs = [(self.c[i] / bm[d]) if bm.get(d) else None for i, d in enumerate(self.dates)]

    def roll_max(self, series, i, n, offset=1):
        """Max of series[i-n-offset+1 .. i-offset], i.e. the n bars before bar i (offset=1)."""
        lo = i - n - offset + 1
        return max(series[lo:i - offset + 1]) if lo >= 0 else None

    def roll_min(self, series, i, n, offset=1):
        lo = i - n - offset + 1
        return min(series[lo:i - offset + 1]) if lo >= 0 else None


def _onset(cond):
    return [bool(cond[i]) and (i == 0 or not cond[i - 1]) for i in range(len(cond))]


def _cmp(a, b, op):
    return [x is not None and y is not None and op(x, y) for x, y in zip(a, b)]


def _gt(a, b): return _cmp(a, b, lambda x, y: x > y)
def _lt(a, b): return _cmp(a, b, lambda x, y: x < y)


# --------------------------------------------------------------------------- signals
# Each returns (buy_state, sell_state): boolean lists; the onset of a state is the trigger.

def _donchian(x):
    up, dn = [False] * x.n, [False] * x.n
    for i in range(56, x.n):
        up[i] = x.c[i] > x.roll_max(x.h, i, 55)
        dn[i] = x.c[i] < x.roll_min(x.l, i, 20)
    return up, dn


def _supertrend_sig(x):
    return [t == 1 for t in x.supertrend], [t == -1 for t in x.supertrend]


def _ema50_cross(x):
    return _gt(x.c, x.ema50), _lt(x.c, x.ema50)


def _ma_cross(x):
    return _gt(x.ema21, x.ema50), _lt(x.ema21, x.ema50)


def _golden_cross(x):
    return _gt(x.sma50, x.sma200), _lt(x.sma50, x.sma200)


def _adx_di(x):
    strong = [a is not None and a >= 20 for a in x.adx]
    up = [s and p is not None and m is not None and p > m for s, p, m in zip(strong, x.plus, x.minus)]
    dn = [s and p is not None and m is not None and m > p for s, p, m in zip(strong, x.plus, x.minus)]
    return up, dn


def _macd_sig(x):
    return _gt(x.macd, x.macd_sig), _lt(x.macd, x.macd_sig)


def _rs_leader(x):
    up, dn = [False] * x.n, [False] * x.n
    for i in range(61, x.n):
        window = x.rs[i - 60:i]
        if x.rs[i] is None or any(r is None for r in window) or x.ema50[i] is None:
            continue
        up[i] = x.rs[i] > max(window) and x.c[i] > x.ema50[i]
        dn[i] = x.rs[i] < min(window) and x.c[i] < x.ema50[i]
    return up, dn


def _high52(x):
    up, dn = [False] * x.n, [False] * x.n
    for i in range(253, x.n):
        up[i] = x.c[i] > max(x.c[i - 252:i]) and (x.relvol[i] or 0) >= 1.0
        dn[i] = x.c[i] < min(x.c[i - 252:i])
    return up, dn


def _rsi2(x):
    up = [r is not None and r < 10 and s is not None and x.c[i] > s for i, (r, s) in enumerate(zip(x.rsi2, x.sma200))]
    dn = [r is not None and r > 90 for r in x.rsi2]
    return up, dn


def _bollinger_rev(x):
    up, dn = [False] * x.n, [False] * x.n
    for i in range(21, x.n):
        if None in (x.bb_lo[i], x.bb_lo[i - 1], x.bb_up[i], x.bb_up[i - 1]):
            continue
        up[i] = x.c[i - 1] < x.bb_lo[i - 1] and x.c[i] >= x.bb_lo[i]
        dn[i] = x.c[i - 1] > x.bb_up[i - 1] and x.c[i] <= x.bb_up[i]
    # An onset of a one-bar event is the event itself.
    return up, dn


def _ibs(x):
    up = [x.ibs[i] < 0.15 and x.sma200[i] is not None and x.c[i] > x.sma200[i] for i in range(x.n)]
    dn = [v > 0.85 for v in x.ibs]
    return up, dn


def _dip_rebound(x):
    up, dn = [False] * x.n, [False] * x.n
    for i in range(221, x.n):
        a, e = x.atr[i], x.ema21[i]
        if not a or e is None or x.sma200[i] is None or x.sma200[i - 20] is None:
            continue
        lows, highs = x.l[i - 3:i + 1], x.h[i - 3:i + 1]
        up[i] = (x.c[i] > x.sma200[i] >= x.sma200[i - 20] and min(lows) <= e - a
                 and x.c[i] > x.h[i - 1] and x.c[i] > x.o[i])
        dn[i] = (x.c[i] < x.sma200[i] <= x.sma200[i - 20] and max(highs) >= e + a
                 and x.c[i] < x.l[i - 1] and x.c[i] < x.o[i])
    return up, dn


def _squeeze(x):
    up, dn = [False] * x.n, [False] * x.n
    for i in range(140, x.n):
        w = [v for v in x.bb_width[i - 120:i] if v is not None]
        if len(w) < 100 or x.bb_up[i] is None:
            continue
        cutoff = sorted(w)[int(0.15 * len(w))]
        squeezed = any(x.bb_width[j] is not None and x.bb_width[j] <= cutoff for j in range(i - 5, i))
        up[i] = squeezed and x.c[i] > x.bb_up[i]
        dn[i] = squeezed and x.c[i] < x.bb_lo[i]
    return up, dn


def _climax(x):
    up, dn = [False] * x.n, [False] * x.n
    for i in range(50, x.n):
        a, e, rv = x.atr[i], x.ema21[i], x.relvol[i]
        if not a or e is None or rv is None:
            continue
        up[i] = x.c[i] < e - 2.5 * a and rv >= 2.0 and x.ibs[i] >= 0.5
        dn[i] = x.c[i] > e + 2.5 * a and rv >= 2.0 and x.ibs[i] <= 0.5
    return up, dn


def _failed_break(x):
    up, dn = [False] * x.n, [False] * x.n
    for i in range(30, x.n):
        for j in range(i - 3, i):
            hi, lo = x.roll_max(x.h, j, 20), x.roll_min(x.l, j, 20)
            if hi is not None and x.c[j] > hi and x.c[i] < hi:
                dn[i] = True
            if lo is not None and x.c[j] < lo and x.c[i] > lo:
                up[i] = True
    return up, dn


def _gap(x):
    up, dn = [False] * x.n, [False] * x.n
    for i in range(25, x.n):
        a, rv = x.atr[i - 1], x.relvol[i]
        if not a or rv is None or rv < 1.5:
            continue
        up[i] = x.o[i] > x.h[i - 1] + 0.5 * a and x.c[i] > x.o[i]
        dn[i] = x.o[i] < x.l[i - 1] - 0.5 * a and x.c[i] < x.o[i]
    return up, dn


def _gap_fill(x):
    """Fade an opening gap that is still open at the close: buy a gap down, sell a gap up (target: the previous close).
    Size and definition match ``server.gaps``: the open is at least half an ATR from the previous close."""
    up, dn = [False] * x.n, [False] * x.n
    for i in range(253, x.n):
        a = x.atr[i - 1]
        if not a:
            continue
        pc = x.c[i - 1]
        if pc - x.o[i] >= 0.5 * a and x.h[i] < pc:
            up[i] = True
        if x.o[i] - pc >= 0.5 * a and x.l[i] > pc:
            dn[i] = True
    return up, dn


def _zscore(x):
    """Two standard deviations from the 20-day mean: buy the stretch below while above the 200-day, sell the stretch above."""
    up = [x.bb_lo[i] is not None and x.sma200[i] is not None and x.c[i] <= x.bb_lo[i] and x.c[i] > x.sma200[i] for i in range(x.n)]
    dn = [x.bb_up[i] is not None and x.c[i] >= x.bb_up[i] for i in range(x.n)]
    return up, dn


def _keel_swing(x):
    from .swing import features
    rows = features(x.bars, x.bench_pairs)
    return [bool(r['setup']) for r in rows], [bool(r['exit']) for r in rows]


SIGNALS = (
    (SignalDef('donchian', 'Donchian breakout', 'Trend',
               'Close above the prior 55-session high', 'Close below the prior 20-session low', 40, 40), _donchian),
    (SignalDef('supertrend', 'Supertrend flip', 'Trend',
               'Supertrend(10, 3×ATR) turns up', 'Supertrend(10, 3×ATR) turns down', 40, 40), _supertrend_sig),
    (SignalDef('ema50_cross', 'EMA50 cross', 'Trend',
               'Close crosses above EMA50', 'Close crosses below EMA50', 30, 30), _ema50_cross),
    (SignalDef('ma_cross', 'EMA21/50 cross', 'Trend',
               'EMA21 crosses above EMA50', 'EMA21 crosses below EMA50', 40, 40), _ma_cross),
    (SignalDef('golden_cross', 'Golden / death cross', 'Trend',
               'SMA50 crosses above SMA200', 'SMA50 crosses below SMA200', 60, 60), _golden_cross),
    (SignalDef('adx_di', 'ADX trend direction', 'Trend',
               '+DI over −DI with ADX ≥ 20', '−DI over +DI with ADX ≥ 20', 30, 30), _adx_di),
    (SignalDef('keel_swing', 'KEEL swing setup', 'Trend',
               'Breakout or EMA21 pullback inside an uptrend with QQQ above EMA50', 'Close below EMA50, or two closes below EMA21', 10, 10), _keel_swing),
    (SignalDef('macd', 'MACD signal cross', 'Momentum',
               'MACD(12,26) crosses above its 9-session signal', 'MACD crosses below its signal', 20, 20), _macd_sig),
    (SignalDef('rs_leader', 'Relative-strength leader', 'Momentum',
               'Price/QQQ at a 60-session high with price above EMA50', 'Price/QQQ at a 60-session low with price below EMA50', 30, 30), _rs_leader),
    (SignalDef('high52', '52-week extreme', 'Momentum',
               'Close above the prior 252-session high on ≥1× volume', 'Close below the prior 252-session low', 40, 40), _high52),
    (SignalDef('rsi2', 'RSI(2) extreme', 'Mean reversion',
               'RSI(2) under 10 while above the 200-day average', 'RSI(2) over 90', 5, 7), _rsi2),
    (SignalDef('bollinger_rev', 'Bollinger re-entry', 'Mean reversion',
               'Close back inside the lower band after closing below it', 'Close back inside the upper band after closing above it', 5, 7), _bollinger_rev),
    (SignalDef('ibs', 'Internal bar strength', 'Mean reversion',
               'Close in the bottom 15% of the day range while above the 200-day', 'Close in the top 15% of the day range', 3, 5), _ibs),
    (SignalDef('dip_rebound', 'Dip rebound / rally failure', 'Mean reversion',
               '1 ATR dip under EMA21 in an uptrend, then a close above the prior high', '1 ATR spike over EMA21 in a downtrend, then a close below the prior low', 7, 10), _dip_rebound),
    (SignalDef('zscore', 'Stretch from the mean', 'Mean reversion',
               'Close 2σ under the 20-day mean while above the 200-day', 'Close 2σ over the 20-day mean', 5, 7), _zscore),
    (SignalDef('squeeze', 'Volatility squeeze break', 'Volatility',
               'Bollinger width in its lowest 15% of 120 sessions, then a close above the upper band', 'Same squeeze, then a close below the lower band', 20, 20), _squeeze),
    (SignalDef('climax', 'Volume climax', 'Price action',
               'Close ≥2.5 ATR under EMA21 on ≥2× volume and in the top half of the range', 'Close ≥2.5 ATR over EMA21 on ≥2× volume and in the bottom half', 10, 10), _climax),
    (SignalDef('failed_break', 'Failed breakout / trap', 'Price action',
               'Close under the prior 20-low recovered within 3 sessions', 'Close over the prior 20-high lost within 3 sessions', 10, 10), _failed_break),
    (SignalDef('gap_fill', 'Gap fade', 'Price action',
               'Gap down of 0.5+ ATR still open at the close (expect a fill)', 'Gap up of 0.5+ ATR still open at the close', 5, 7), _gap_fill),
    (SignalDef('gap', 'Gap and go', 'Price action',
               'Open >0.5 ATR above the prior high, closes up, ≥1.5× volume', 'Open >0.5 ATR below the prior low, closes down, ≥1.5× volume', 10, 10), _gap),
)

DEFS = {d.id: d for d, _ in SIGNALS}
WARMUP = 252


def compute(bars, benchmark_pairs=()):
    """Return (context, {signal_id: {'buy': [bool], 'sell': [bool]}}) of onset triggers."""
    x = Context(bars, benchmark_pairs)
    x.bench_pairs = list(benchmark_pairs)
    out = {}
    for d, fn in SIGNALS:
        buy, sell = fn(x)
        buy, sell = _onset(buy), _onset(sell)
        for i in range(min(WARMUP, x.n)):
            buy[i] = sell[i] = False
        out[d.id] = {'buy': buy, 'sell': sell}
    return x, out


def stance_series(ttl, buy, sell):
    """+1 / −1 / 0 per bar: the latest trigger if it is under ``ttl`` sessions old (same-bar
    buy and sell cancel). Causal: bar i depends on triggers at or before i only."""
    out, last_i, last_v = [0] * len(buy), None, 0
    for i in range(len(buy)):
        if buy[i] or sell[i]:
            last_i, last_v = i, (0 if buy[i] and sell[i] else 1 if buy[i] else -1)
        out[i] = last_v if last_i is not None and i - last_i < ttl else 0
    return out


def stances(trigs, enabled=None):
    """{signal_id: stance series}. ``enabled`` optionally limits which (id, side) may vote."""
    out = {}
    for d, _ in SIGNALS:
        t = trigs[d.id]
        buy = t['buy'] if enabled is None or (d.id, 'buy') in enabled else [False] * len(t['buy'])
        sell = t['sell'] if enabled is None or (d.id, 'sell') in enabled else [False] * len(t['sell'])
        out[d.id] = stance_series(d.ttl, buy, sell)
    return out


def conviction_at(st, i):
    """Mean stance within each family, summed across families: range −5…+5, equal weights."""
    by_family = {}
    for d, _ in SIGNALS:
        by_family.setdefault(d.family, []).append(st[d.id][i])
    parts = {f: sum(v) / len(v) for f, v in by_family.items()}
    return sum(parts.values()), parts


BANDS = ((1.5, 'Strong buy'), (0.75, 'Buy'), (-0.75, 'Neutral'), (-1.5, 'Sell'))


def conviction_label(score):
    for floor, label in BANDS:
        if score >= floor:
            return label
    return 'Strong sell'


# --------------------------------------------------------------------------- sensitivity dial
# Rules fixed before evaluation. A signal is "fresh" for FRESH sessions after it fires.
# strict   : the KEEL swing engine's own setup/exit trigger.
# balanced : at least 3 more fresh buys than sells (or the reverse), across 2+ families.
# active   : any surplus of fresh buys over sells (or the reverse).
DIAL = ('strict', 'balanced', 'active')
DIAL_RULES = {
    'strict': 'KEEL swing setup (buy) or swing exit (sell) fired in the last 3 sessions',
    'balanced': '3+ more fresh buy than sell triggers, from at least 2 families',
    'active': 'Any surplus of fresh buy over sell triggers (or the reverse)',
}
FRESH = 3


def fresh_arrays(trigs, n):
    """Per-bar counts of distinct signals (and families) with a trigger in the last FRESH sessions."""
    buys, sells = [0] * n, [0] * n
    fam_b = [set() for _ in range(n)]
    fam_s = [set() for _ in range(n)]
    for d, _ in SIGNALS:
        t = trigs[d.id]
        for side, cnt, fam in (('buy', buys, fam_b), ('sell', sells, fam_s)):
            last = -10 ** 9
            for i in range(n):
                if t[side][i]:
                    last = i
                if i - last < FRESH:
                    cnt[i] += 1
                    fam[i].add(d.family)
    sw = trigs['keel_swing']
    sw_b, sw_s = [False] * n, [False] * n
    lb = ls = -10 ** 9
    for i in range(n):
        if sw['buy'][i]:
            lb = i
        if sw['sell'][i]:
            ls = i
        sw_b[i], sw_s[i] = i - lb < FRESH, i - ls < FRESH
    return {'buys': buys, 'sells': sells, 'fam_buys': [len(s) for s in fam_b],
            'fam_sells': [len(s) for s in fam_s], 'swing_buy': sw_b, 'swing_sell': sw_s}


def dial_state(fa, setting, i):
    net = fa['buys'][i] - fa['sells'][i]
    if setting == 'strict':
        b, s = fa['swing_buy'][i], fa['swing_sell'][i]
        return 'neutral' if b == s else 'buy' if b else 'sell'
    if setting == 'balanced':
        if net >= 3 and fa['fam_buys'][i] >= 2:
            return 'buy'
        if net <= -3 and fa['fam_sells'][i] >= 2:
            return 'sell'
        return 'neutral'
    return 'buy' if net > 0 else 'sell' if net < 0 else 'neutral'


def dial_series(fa, setting, n):
    out = [dial_state(fa, setting, i) for i in range(n)]
    for i in range(min(WARMUP, n)):
        out[i] = 'neutral'
    return out


# Plain-English meaning of each trigger, for the interface.
PLAIN = {
    'donchian': ('Price broke above its 55-day high (trend breakout).', 'Price fell below its 20-day low (trend breakdown).'),
    'supertrend': ('The Supertrend trend indicator flipped to up.', 'The Supertrend trend indicator flipped to down.'),
    'ema50_cross': ('Price moved back above its 50-day average.', 'Price dropped below its 50-day average.'),
    'ma_cross': ('The 21-day average crossed above the 50-day average.', 'The 21-day average crossed below the 50-day average.'),
    'golden_cross': ('The 50-day average crossed above the 200-day (golden cross).', 'The 50-day average crossed below the 200-day (death cross).'),
    'adx_di': ('Upward pressure overtook downward pressure in a strong trend.', 'Downward pressure overtook upward pressure in a strong trend.'),
    'keel_swing': ('KEEL swing setup: a breakout or pullback bounce inside an uptrend.', 'Trend weakened: closed below the 50-day, or twice below the 21-day.'),
    'macd': ('Momentum turned up (MACD crossed above its signal line).', 'Momentum turned down (MACD crossed below its signal line).'),
    'rs_leader': ('Outperforming the Nasdaq-100, at a 60-day relative high.', 'Underperforming the Nasdaq-100, at a 60-day relative low.'),
    'high52': ('New 52-week high on healthy volume.', 'New 52-week low.'),
    'rsi2': ('Sharp short-term sell-off inside an uptrend (oversold bounce setup).', 'Sharp short-term spike (overbought).'),
    'bollinger_rev': ('Price recovered from below its lower volatility band.', 'Price fell back from above its upper volatility band.'),
    'ibs': ('Closed near the bottom of the day\'s range inside an uptrend.', 'Closed near the top of the day\'s range.'),
    'dip_rebound': ('Dipped under its 21-day average in an uptrend, then turned up.', 'Spiked over its 21-day average in a downtrend, then turned down.'),
    'squeeze': ('Broke out upward after a quiet, tight-range squeeze.', 'Broke down after a quiet, tight-range squeeze.'),
    'climax': ('Heavy-volume capitulation sell-off (possible low).', 'Heavy-volume blow-off rally (possible top).'),
    'failed_break': ('A breakdown failed and reversed up (bear trap).', 'A breakout failed and reversed down (bull trap).'),
    'gap': ('Gapped up on heavy volume and held the gain.', 'Gapped down on heavy volume and held the loss.'),
    'gap_fill': ('Opened well below the previous close and never got back to it: a gap still open (price often revisits it, but no more than any level that far away).', 'Opened well above the previous close and never came back to it: a gap still open.'),
    'zscore': ('Two standard deviations below its 20-day average while the long trend is up (stretched down).', 'Two standard deviations above its 20-day average (stretched up).'),
}
assert set(PLAIN) == {d.id for d, _ in SIGNALS}
