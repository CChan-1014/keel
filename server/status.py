"""Descriptive daily status: where price sits, not where it will go.

Causal and prefix-invariant: only confirmed pivots (five right-hand bars) and
completed bars are used. Nothing here is a forecast or a trade signal; the
2016-2026 studies on MSTR/TSLA found no dependable dip-buy or trim rule.
"""
from .engine import _pivots, _sma_series
from .indicators import atr_adx, ema, validate_bars

PIVOT_LOOKBACK = 126
RANGE_WINDOW = 40


def _gap(price, level, atr):
    return None if level is None else {'price': level, 'pct': level / price - 1, 'atr': (level - price) / atr}


def build_status(bars, market_ok=None):
    validate_bars(bars)
    n = len(bars)
    if n < 210:
        return None
    closes = [b['close'] for b in bars]
    e21, e50, s200 = ema(closes, 21), ema(closes, 50), _sma_series(closes, 200)
    atr, adx, plus, minus = atr_adx(bars)
    i, c, a = n - 1, closes[-1], atr[-1]
    if not a or a <= 0 or adx[i] is None:
        return None
    highs, lows = _pivots(bars)
    lo_bound = n - PIVOT_LOOKBACK
    sup_idx = [j for j in lows if j >= lo_bound and bars[j]['low'] < c]
    res_idx = [j for j in highs if j >= lo_bound and bars[j]['high'] > c]
    support = max((bars[j]['low'] for j in sup_idx), default=None)
    resistance = min((bars[j]['high'] for j in res_idx), default=None)
    win = bars[-RANGE_WINDOW:]
    hi, lo = max(b['high'] for b in win), min(b['low'] for b in win)
    year = bars[-252:]
    y_hi, y_lo = max(b['high'] for b in year), min(b['low'] for b in year)
    uptrend_stack = c > e21[i] > e50[i] and e50[i] > e50[i-5]
    downtrend_stack = c < e21[i] < e50[i] and e50[i] < e50[i-5]
    if adx[i] >= 20 and uptrend_stack and plus[i] > minus[i]:
        regime = 'Uptrend'
    elif adx[i] >= 20 and downtrend_stack and minus[i] > plus[i]:
        regime = 'Downtrend'
    elif adx[i] < 20:
        regime = 'Range / weak trend'
    elif c > e50[i] and e50[i] > e50[i-5]:
        regime = 'Uptrend pullback'
    else:
        regime = 'Mixed'
    above = lambda v: None if v is None else c > v
    gates = [
        {'name': 'Price > EMA21 > rising EMA50', 'ok': bool(uptrend_stack)},
        {'name': 'ADX ≥ 20 and +DI > −DI', 'ok': bool(adx[i] >= 20 and plus[i] > minus[i])},
        {'name': 'QQQ above its EMA50', 'ok': bool(market_ok)},
    ]
    return {
        'as_of': bars[-1]['date'], 'close': c, 'atr14': a, 'adx14': adx[i], 'regime': regime,
        'vs_ema21': {'price': e21[i], 'atr': (c - e21[i]) / a, 'above': c > e21[i]},
        'vs_ema50': {'price': e50[i], 'atr': (c - e50[i]) / a, 'above': c > e50[i]},
        'vs_sma200': None if s200[i] is None else {'price': s200[i], 'atr': (c - s200[i]) / a, 'above': c > s200[i]},
        'support': _gap(c, support, a), 'resistance': _gap(c, resistance, a),
        'pivot_lookback_sessions': PIVOT_LOOKBACK,
        'range_position': (c - lo) / (hi - lo) if hi > lo else 0.5,
        'range_window': RANGE_WINDOW, 'range_low': lo, 'range_high': hi,
        'year_high_pct': c / y_hi - 1, 'year_low_pct': c / y_lo - 1,
        'gates': gates, 'gates_passed': sum(g['ok'] for g in gates),
        'caveat': 'Descriptive only. Dip-buying and trimming rules tested on MSTR/TSLA 2016–2026 showed no edge.',
    }
