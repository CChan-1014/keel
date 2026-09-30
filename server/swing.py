"""Long-only daily swing research. Fixed defaults, never fitted to reported P&L.

Signals form after a completed close; orders execute at the next open. This
module does not place orders or know the user's holdings. Indicator features
and trade events are prefix invariant: appending future bars cannot alter them.
"""
from dataclasses import asdict, dataclass
import math

from .indicators import atr_adx, ema, validate_bars
from .engine import _rsi_series


@dataclass(frozen=True)
class Config:
    risk_fraction: float = 0.005
    max_allocation: float = 0.25
    cost_bps: float = 10.0  # total assumed friction per side, not a broker quote
    max_hold: int = 10
    adx_min: float = 20.0
    breakout_volume: float = 1.25
    min_rr: float = 1.5
    target_r: float = 2.0
    max_gap_atr: float = 0.5
    cooldown: int = 3

    def __post_init__(self):
        if not (0 < self.risk_fraction <= 1 and 0 < self.max_allocation <= 1):
            raise ValueError("risk and allocation must be in (0, 1]")
        if not (0 <= self.cost_bps < 1000) or self.max_hold < 1 or self.cooldown < 0:
            raise ValueError("invalid execution settings")


def features(bars, benchmark_pairs=(), config=Config()):
    validate_bars(bars)
    closes = [b['close'] for b in bars]
    fast, slow = ema(closes, 21), ema(closes, 50)
    atr, adx, plus, minus = atr_adx(bars)
    rsi = _rsi_series(closes)
    pairs = sorted(dict(benchmark_pairs).items())
    bm_values = [v for _, v in pairs]
    bm_ema = ema(bm_values, 50)
    bm = {d: (v, bm_ema[i]) for i, (d,v) in enumerate(pairs)}
    rows = []
    for i,b in enumerate(bars):
        row = {'date': b['date'], 'close': b['close'], 'ema21': fast[i], 'ema50': slow[i],
               'atr14': atr[i], 'adx14': adx[i], 'rsi14': rsi[i], 'relative_volume': None,
               'setup': None, 'plan': None, 'exit': False, 'reasons': []}
        rows.append(row)
        if i < 60 or atr[i] is None or atr[i] <= 0:
            row['reasons'] = ['Need at least 61 valid daily bars and positive ATR.']
            continue
        a, c = atr[i], b['close']
        avg_volume = sum(x['volume'] for x in bars[i-20:i])/20
        rv = b['volume']/avg_volume if avg_volume else None
        row['relative_volume'] = rv
        row['exit'] = c < slow[i] or (c < fast[i] and closes[i-1] < fast[i-1])
        bullish = c > fast[i] > slow[i] and slow[i] > slow[i-5]
        strength = adx[i] >= config.adx_min and plus[i] > minus[i]
        market = bm.get(b['date'])
        market_ok = market is not None and market[1] is not None and market[0] > market[1]
        row['market_ok'] = market_ok
        if not bullish: row['reasons'].append('Price / EMA21 / rising EMA50 are not aligned upward.')
        if not strength: row['reasons'].append('ADX or directional movement does not confirm an uptrend.')
        if not market_ok: row['reasons'].append('QQQ is below its EMA50 or its same-session history is unavailable.')
        if rv is None or rv <= 0: row['reasons'].append('Usable volume is unavailable.')
        if not (bullish and strength and market_ok and rv):
            continue
        prior_high = max(x['high'] for x in bars[i-20:i])
        breakout = c > prior_high + 0.1*a and rv >= config.breakout_volume
        pullback_touch = any(fast[j] is not None and abs(bars[j]['low']-fast[j]) <= 0.5*a for j in range(i-5,i))
        pullback = pullback_touch and c > bars[i-1]['high'] and 40 <= rsi[i] <= 70 and rv >= 1.0
        if not (breakout or pullback):
            row['reasons'].append('Await a confirmed 20-session breakout or EMA21 pullback recovery with volume.')
            continue
        # An EMA-distance cap would reject most valid breakouts by construction.
        # For breakouts cap the one-day expansion; for pullbacks cap EMA distance.
        if (breakout and (c-closes[i-1])/a > 2.0) or (not breakout and (c-fast[i])/a > 2.0):
            row['reasons'].append('Entry is extended beyond the setup-specific 2 ATR limit.')
            continue
        structure = prior_high if breakout else min(x['low'] for x in bars[i-4:i+1])
        stop = min(c-1.5*a, structure-0.25*a)
        risk = c-stop
        if stop <= 0 or risk > 3*a:
            row['reasons'].append('The structural stop is wider than the 3 ATR risk limit.')
            continue
        target = c+config.target_r*risk
        if not breakout and prior_high > c:
            target = min(target, prior_high-0.1*a)
        # Include estimated entry and exit costs in the reward/risk screen.
        cost = config.cost_bps/10000
        rr = (target*(1-cost)-c*(1+cost))/(c*(1+cost)-stop*(1-cost))
        if rr < config.min_rr:
            row['reasons'].append('Nearby resistance or costs leave less than the minimum reward/risk.')
            continue
        row['setup'] = 'Breakout' if breakout else 'Pullback'
        row['plan'] = {'reference': c, 'stop': stop, 'target': target, 'rr': rr,
                       'min_open': c-config.max_gap_atr*a, 'max_open': c+config.max_gap_atr*a}
        row['reasons'] = [f"{row['setup']} confirmed at the close; consider only the next regular-session open."]
    return rows


def intrabar_exit(position, bar):
    """Opening gaps first; if both barriers trade afterward, stop wins."""
    stop, target = position['stop'], position['target']
    if bar['open'] <= stop: return bar['open'], 'Gap through stop'
    if bar['open'] >= target: return target, 'Target at open'
    if bar['low'] <= stop: return stop, 'Stop' if bar['high'] < target else 'Both touched: stop first'
    if bar['high'] >= target: return target, 'Target'
    return None


def replay(bars, rows, config=Config(), start_index=252, initial_cash=100000.0):
    if len(rows) != len(bars): raise ValueError('one feature row per bar is required')
    cost = config.cost_bps/10000
    cash, position, pending, sell_pending = initial_cash, None, None, None
    last_exit = -10**9
    trades, events, curve, canceled = [], [], [], []
    exposed = 0
    start_index = max(61, start_index)
    for i in range(start_index, len(bars)):
        b, row = bars[i], rows[i]
        in_market_today = position is not None
        if position and sell_pending:
            exit_fill = (b['open'], sell_pending)
        else:
            exit_fill = None
        if position is None and pending is not None:
            p, sig = pending['plan'], pending
            entry = b['open']*(1+cost)
            initial_risk = entry-p['stop']*(1-cost)
            rr = (p['target']*(1-cost)-entry)/initial_risk if initial_risk > 0 else -1
            if p['min_open'] <= b['open'] <= p['max_open'] and rr >= config.min_rr and initial_risk > 0:
                units = math.floor(min(cash*config.risk_fraction/initial_risk,
                                       cash*config.max_allocation/entry, cash/entry))
                if units > 0:
                    position = {'entry':entry, 'entry_date':b['date'], 'entry_i':i,
                                'signal_date':sig['date'], 'setup':sig['setup'], 'units':units,
                                'stop':p['stop'], 'initial_stop':p['stop'], 'target':p['target'],
                                'risk_cash':units*initial_risk}
                    cash -= units*entry
                    in_market_today = True
                    events.append({'date':b['date'],'side':'BUY','price':entry,'reason':sig['setup']})
            else:
                canceled.append({'date':b['date'],'reason':'Opening gap or net reward/risk failed the entry rule.'})
        pending = None
        sell_pending = None
        if position and exit_fill is None:
            exit_fill = intrabar_exit(position, b)
        if position and exit_fill:
            raw_price, why = exit_fill
            exit_price = raw_price*(1-cost)
            proceeds = position['units']*exit_price
            pnl = position['units']*(exit_price-position['entry'])
            cash += proceeds
            trades.append({**position, 'exit_date':b['date'], 'exit':exit_price, 'reason':why,
                           'pnl':pnl, 'return':exit_price/position['entry']-1,
                           'r_multiple':pnl/position['risk_cash'], 'bars_held':i-position['entry_i']+1})
            events.append({'date':b['date'],'side':'SELL','price':exit_price,'reason':why})
            position = None
            last_exit = i
        if position:
            # Only the following bar may use a stop calculated at today's close.
            if b['close'] >= position['entry'] + (position['entry']-position['initial_stop']):
                position['stop'] = max(position['stop'], b['close']-2*row['atr14'])
            if row['exit']: sell_pending = 'Trend exit at next open'
            elif i-position['entry_i']+1 >= config.max_hold: sell_pending = 'Time exit at next open'
        elif row['setup'] and i-last_exit >= config.cooldown:
            pending = row
        exposed += int(in_market_today)
        equity = cash + (position['units']*b['close'] if position else 0)
        curve.append({'date':b['date'], 'equity':equity})
    equity_values = [initial_cash]+[x['equity'] for x in curve]
    peak, dd = initial_cash, 0.0
    for value in equity_values:
        peak = max(peak,value)
        dd = min(dd,value/peak-1)
    wins = [t for t in trades if t['pnl'] > 0]
    losses = [t for t in trades if t['pnl'] < 0]
    n, k = len(trades), len(wins)
    ci = None
    if n:
        z, p = 1.96, k/n
        center = (p+z*z/(2*n))/(1+z*z/n)
        half = z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/(1+z*z/n)
        ci = [center-half, center+half]
    benchmark = None
    if curve:
        benchmark = bars[-1]['close']*(1-cost)/(bars[start_index]['open']*(1+cost))-1
    stats = {'trades':n, 'win_rate':k/n if n else None, 'win_rate_interval':ci,
             'expectancy_r':sum(t['r_multiple'] for t in trades)/n if n else None,
             'profit_factor':sum(t['pnl'] for t in wins)/-sum(t['pnl'] for t in losses) if losses else None,
             'net_return':equity_values[-1]/initial_cash-1, 'max_drawdown':dd,
             'exposure':exposed/len(curve) if curve else 0, 'buy_hold_return':benchmark,
             'average_bars':sum(t['bars_held'] for t in trades)/n if n else None,
             'from':curve[0]['date'] if curve else None, 'to':curve[-1]['date'] if curve else None,
             'canceled_entries':len(canceled), 'cost_bps_per_side':config.cost_bps}
    return {'stats':stats,'trades':trades,'events':events,'equity':curve,
            'open_position':position,'pending_entry':pending,'pending_exit':sell_pending,
            'canceled':canceled}


def build_swing(bars, benchmark_pairs=(), config=Config()):
    rows = features(bars, benchmark_pairs, config)
    result = replay(bars,rows,config)
    # A recent chronological check starts flat; it never selects parameters.
    recent = replay(bars,rows,config,start_index=max(252,len(bars)-252))
    current = rows[-1]
    action = 'Buy setup' if current['setup'] else 'Exit / avoid' if current['exit'] else 'Wait'
    recent_n = recent['stats']['trades']
    return {'label':action, 'as_of':bars[-1]['date'], 'mode':'Paper research — long only',
            'action_if_flat':action if action != 'Exit / avoid' else 'Avoid new longs',
            'action_if_long':'Review exit at next open' if current['exit'] else 'Manage the existing stop; do not add automatically',
            'reasons':current['reasons'], 'plan':current['plan'],
            'metrics':{k:current.get(k) for k in ('ema21','ema50','atr14','adx14','rsi14','relative_volume','market_ok')},
            'config':asdict(config), 'stats':result['stats'], 'recent':recent['stats'],
            'evidence':'Insufficient recent trades' if recent_n < 30 else 'Retrospective paper results; forward validation required',
            'event_calendar':'Not connected — check earnings, deliveries, financing and major macro releases before any entry.',
            'paper_position':result['open_position'], 'paper_pending_exit':result['pending_exit'],
            'events':result['events'], 'recent_trades':result['trades'][-10:]}
