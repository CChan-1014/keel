"""Long-only trend rider: enter on a close above the prior N-session high, then
trail a chandelier stop (highest close since entry minus k ATR). No profit
target and no time stop, so a winner can run. Causal: signals form at the close,
orders fill at the next open, stops are evaluated against later bars only.
Defaults are declared before evaluation; results are exploratory.
"""
from dataclasses import asdict, dataclass

from .engine import _sma_series
from .indicators import atr_adx, ema, validate_bars


@dataclass(frozen=True)
class RiderConfig:
    lookback: int = 50          # breakout window (prior sessions, excluding today)
    trail_atr: float = 3.0      # chandelier distance
    max_chase_atr: float = 1.0  # skip if the next open gaps more than this above the close
    trend_filter: str = 'ema50'  # 'ema50', 'sma200' or 'none'
    cost_bps: float = 10.0
    allocation: float = 1.0     # fraction of equity in the position when long


def _filter_ok(kind, c, e50, s200):
    if kind == 'none': return True
    if kind == 'ema50': return e50 is not None and c > e50
    return s200 is not None and c > s200


def run(bars, cfg=RiderConfig(), start_index=252):
    validate_bars(bars)
    closes = [b['close'] for b in bars]
    e50, s200 = ema(closes, 50), _sma_series(closes, 200)
    atr = atr_adx(bars)[0]
    cost, eq, pos = cfg.cost_bps / 10000, 1.0, None
    curve, trades, events, pending, exposed = [], [], [], None, 0
    for i in range(start_index, len(bars)):
        b = bars[i]
        ret_today = 0.0
        if pos is None and pending is not None:
            gap_ok = b['open'] <= bars[i-1]['close'] + cfg.max_chase_atr * atr[i-1]
            if gap_ok and b['open'] > pending:
                entry = b['open'] * (1 + cost)
                pos = {'entry': entry, 'entry_date': b['date'], 'entry_i': i, 'stop': pending,
                       'init_stop': pending, 'peak': b['open']}
                events.append({'date': b['date'], 'side': 'BUY', 'price': entry, 'reason': f'{cfg.lookback}-session breakout'})
                ret_today = cfg.allocation * (b['close'] / entry - 1)
        pending = None
        if pos and pos['entry_i'] != i:
            prev_c = bars[i-1]['close']
            stop = pos['stop']
            if b['open'] <= stop: fill, why = b['open'], 'Gap through trailing stop'
            elif b['low'] <= stop: fill, why = stop, 'Trailing stop'
            else: fill = None
            if fill is not None:
                x = fill * (1 - cost)
                ret_today = cfg.allocation * (x / prev_c - 1)
                trades.append({**pos, 'exit_date': b['date'], 'exit': x, 'reason': why,
                               'return': x / pos['entry'] - 1, 'bars_held': i - pos['entry_i'] + 1,
                               'r_multiple': (x / pos['entry'] - 1) / (1 - pos['init_stop'] / pos['entry'])})
                events.append({'date': b['date'], 'side': 'SELL', 'price': x, 'reason': why})
                pos = None
            else:
                ret_today = cfg.allocation * (b['close'] / prev_c - 1)
        if pos:
            pos['peak'] = max(pos['peak'], b['close'])
            pos['stop'] = max(pos['stop'], pos['peak'] - cfg.trail_atr * atr[i])
            exposed += 1
        eq *= 1 + ret_today
        curve.append({'date': b['date'], 'equity': eq})
        if pos is None and atr[i] and i >= cfg.lookback + 1 and _filter_ok(cfg.trend_filter, b['close'], e50[i], s200[i]):
            if b['close'] > max(x['high'] for x in bars[i-cfg.lookback:i]):
                pending = b['close'] - cfg.trail_atr * atr[i]
    r = _stats(bars, start_index, curve, trades, events, pos, exposed, cfg)
    r['pending_stop'] = pending
    return r


def _stats(bars, start, curve, trades, events, pos, exposed, cfg, pending=None):
    peak, dd = 1.0, 0.0
    for p in curve:
        peak = max(peak, p['equity']); dd = min(dd, p['equity'] / peak - 1)
    wins = [t for t in trades if t['return'] > 0]
    n = len(trades)
    yrs = len(curve) / 252
    gross_w = sum(t['return'] for t in wins); gross_l = -sum(t['return'] for t in trades if t['return'] <= 0)
    return {'stats': {'trades': n, 'win_rate': len(wins) / n if n else None,
                      'mean_return': sum(t['return'] for t in trades) / n if n else None,
                      'median_return': sorted(t['return'] for t in trades)[n // 2] if n else None,
                      'profit_factor': gross_w / gross_l if gross_l else None,
                      'total_return': curve[-1]['equity'] - 1, 'cagr': curve[-1]['equity'] ** (1 / yrs) - 1,
                      'max_drawdown': dd, 'exposure': exposed / len(curve),
                      'buy_hold': bars[-1]['close'] / bars[start]['open'] - 1,
                      'avg_bars': sum(t['bars_held'] for t in trades) / n if n else None,
                      'from': curve[0]['date'], 'to': curve[-1]['date']},
            'trades': trades, 'events': events, 'equity': curve, 'open_position': pos,
            'config': asdict(cfg)}


def build_rider(bars, cfg=RiderConfig()):
    """Dashboard payload: state today, open position, evidence and chart events."""
    if len(bars) < 260:
        return None
    r = run(bars, cfg)
    last, pos, pending = bars[-1], r['open_position'], r['pending_stop']
    atr = atr_adx(bars)[0][-1]
    level = max(x['high'] for x in bars[-cfg.lookback:])
    if pos:
        label = 'Long'
        now = (f"Paper long since {pos['entry_date']} ({last['close'] / pos['entry'] - 1:+.1%}). "
               f"Trailing stop {pos['stop']:.2f} (raise-only); exit only if price trades through it.")
    elif pending is not None:
        label = 'Buy setup'
        now = (f"Closed above the prior {cfg.lookback}-session high. Consider only the next regular-session open; "
               f"skip if it gaps more than {cfg.max_chase_atr:g} ATR above {last['close']:.2f}. Initial stop {pending:.2f}.")
    else:
        label = 'Flat'
        now = f"No breakout. A close above {level:.2f} (prior {cfg.lookback}-session high) would set up an entry."
    st = r['stats']
    return {'label': label, 'as_of': last['date'], 'now': now, 'breakout_level': level, 'atr14': atr,
            'position': pos and {k: pos[k] for k in ('entry_date', 'entry', 'stop', 'init_stop')},
            'pending_stop': pending, 'stats': st, 'events': r['events'], 'recent_trades': [
                {k: t[k] for k in ('entry_date', 'exit_date', 'return', 'reason', 'bars_held')} for t in r['trades'][-8:]],
            'config': r['config'],
            'caveat': ('Retrospective, exploratory. Wins are rare and large: most trades lose a little. '
                       'Fully allocated rider drawdowns reached −36% to −60% in the MSTR/TSLA replay; size accordingly.')}
