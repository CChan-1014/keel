"""Cross-universe evidence for every KEEL signal.

python -m server.research            # writes validation/signal_evidence.json (about a minute)

What is measured, and why it is shaped this way
-----------------------------------------------
1. Event study. For each trigger, the forward return from the NEXT OPEN to the close ``h``
   sessions later, minus the same ticker's causal expanding-window average forward return
   over completed earlier outcomes. The baseline removes the drift of a stock that simply
   went up (MSTR and TSLA rose >10x over the sample); a bullish signal must beat "a random
   day", a bearish one must precede below-average returns. Events closer than ``h`` sessions
   on the same ticker are dropped so overlapping windows are not double counted.
2. Uncertainty. Confidence intervals come from a block bootstrap over calendar months:
   many names trigger on the same market-wide days, so independent-event standard errors
   would be far too small. Primary horizon and the decision rule are fixed below; p-values
   across the 2 x N signal sides are Benjamini-Hochberg adjusted.
3. Holdouts. Results are split by time (before / from 2022) and by ticker (alternating
   sorted list; MSTR and TSLA count as design names because earlier KEEL work used them).
4. Trades. Each BUY signal is replayed through ``swing.replay`` (next-open fill, gap
   rules, costs, stop-first) with one generic plan for all signals: stop 2 ATR, target 4 ATR,
   trail after +1R, time exit by the signal's declared ``hold``, early exit on its own SELL.
   A random-entry null keeps the exits and randomizes entry dates, so any excess is credited
   to entry timing rather than to the exit policy riding a bull market.
5. Conviction score. Forward edge by score band, and a walk-forward version in which a
   signal side may vote in year Y only if, using outcomes completed before Y, its pooled
   edge was positive with t >= 1.

Nothing is tuned on these results. Signal parameters are the textbook values in
``signals.py``. The verdict rule below was written before the first run.
"""
import argparse
import hashlib
import json
import math
import random
import time
from collections import defaultdict
from pathlib import Path

from . import signals as S
from . import stats as ST
from . import oracle as ORC
from .indicators import sanitize_bars, validate_bars
from .swing import Config, replay

HORIZONS = (5, 10, 21)
PRIMARY = 10
SPLIT = '2022-01-01'
FOCUS = ('MSTR', 'TSLA')
COST = 0.0010
BOOT = 2000
MIN_BASE = 200
FACTOR_NAMES = ('SPY', 'IWM')   # used as factor proxies, so excluded from alpha-adjusted tests
T_HURDLE = 3.0                  # Harvey-Liu-Zhu bar for a newly claimed predictor
DSR_BAR = 0.95


# ------------------------------------------------------------------ data

def load(root):
    root = Path(root)
    bench = json.loads((root / 'QQQ.json').read_text())
    data = {s: json.loads((root / f'{s}.json').read_text()) for s in FOCUS}
    for p in sorted((root / 'universe').glob('*.json')):
        if not p.stem.startswith('_') and p.stem not in data:
            bars, _ = sanitize_bars(json.loads(p.read_text()))
            data[p.stem] = bars
    for bars in data.values():
        validate_bars(bars)
    others = sorted(s for s in data if s not in FOCUS)
    group = {s: 'design' for s in FOCUS}
    group.update({s: ('design' if k % 2 == 0 else 'holdout') for k, s in enumerate(others)})
    return data, bench, group


def make_factors(data, bench):
    """Date-indexed open/close for the three factor proxies: market (SPY), size (IWM-SPY), growth (QQQ-SPY)."""
    series = {'SPY': data['SPY'], 'IWM': data['IWM'], 'QQQ': bench}
    return {k: {'o': {b['date']: b['open'] for b in v}, 'c': {b['date']: b['close'] for b in v}} for k, v in series.items()}


def _fac(F, name, d0, d1, field0, field1):
    a, b = F[name][field0].get(d0), F[name][field1].get(d1)
    return None if a is None or b is None else b / a - 1


def _factor_triplet(F, d0, d1, f0, f1):
    spy, iwm, qqq = (_fac(F, k, d0, d1, f0, f1) for k in ('SPY', 'IWM', 'QQQ'))
    return None if None in (spy, iwm, qqq) else (spy, iwm - spy, qqq - spy)


def alpha_returns(x, fwd, F):
    """Forward returns net of market, size and growth exposure using betas known BEFORE the signal bar."""
    n, dates, c = x.n, x.dates, x.c
    y = [None] + [c[i] / c[i - 1] - 1 for i in range(1, n)]
    daily = [None] + [_factor_triplet(F, dates[i - 1], dates[i], 'c', 'c') for i in range(1, n)]
    cols = [[(t[k] if t else None) for t in daily] for k in range(3)]
    betas = ST.rolling_betas(y, cols)
    afwd, abase = {}, {}
    for h in HORIZONS:
        a = [None] * n
        for j in range(n):
            if fwd[h][j] is None or betas[j] is None:
                continue
            f = _factor_triplet(F, dates[j + 1], dates[j + h], 'o', 'c')
            if f is not None:
                a[j] = fwd[h][j] - sum(b * v for b, v in zip(betas[j], f))
        b_, total, count = [None] * n, 0.0, 0
        for i in range(n):
            j = i - h
            if j >= 0 and a[j] is not None:
                total += a[j]
                count += 1
            b_[i] = total / count if count >= MIN_BASE else None
        afwd[h], abase[h] = a, b_
    return afwd, abase


def prep(sym, bars, bench_pairs, factors=None):
    x, trig = S.compute(bars, bench_pairs)
    n, o, c = x.n, x.o, x.c
    fwd, base = {}, {}
    for h in HORIZONS:
        f = [c[j + h] / o[j + 1] - 1 if j + h < n else None for j in range(n)]
        b, total, count = [None] * n, 0.0, 0
        for i in range(n):
            j = i - h
            if j >= 0 and f[j] is not None:
                total += f[j]
                count += 1
            b[i] = total / count if count >= MIN_BASE else None
        fwd[h], base[h] = f, b
    p = {'sym': sym, 'x': x, 'trig': trig, 'fwd': fwd, 'base': base, 'afwd': None, 'abase': None}
    if factors is not None and sym not in FACTOR_NAMES:
        p['afwd'], p['abase'] = alpha_returns(x, fwd, factors)
    return p


# ------------------------------------------------------------------ statistics

def events_at(p, indices, side, h, dedupe=True, alpha=False):
    """(index, date, month, raw, edge, outcome_date); edge > 0 always means 'signal was useful'.
    With ``alpha`` the returns are net of market/size/growth exposure (None if unavailable)."""
    out, last = [], -10 ** 9
    x = p['x']
    fwd, base = (p['afwd'], p['abase']) if alpha else (p['fwd'], p['base'])
    if fwd is None:
        return out
    sign = 1.0 if side == 'buy' else -1.0
    for i in indices:
        if i < S.WARMUP:
            continue
        f, b = fwd[h][i], base[h][i]
        if f is None or b is None or (dedupe and i - last < h):
            continue
        last = i
        out.append((i, x.dates[i], x.dates[i][:7], f, sign * (f - b), x.dates[i + h]))
    return out


def events_for(p, sid, side, h, dedupe=True, alpha=False):
    trig = p['trig'][sid][side]
    return events_at(p, [i for i, t in enumerate(trig) if t], side, h, dedupe, alpha)


def monthly_means(ev):
    months = defaultdict(lambda: [0.0, 0])
    for e in ev:
        months[e[2]][0] += e[4]
        months[e[2]][1] += 1
    return [months[m][0] / months[m][1] for m in sorted(months)]


def summarize(ev):
    n = len(ev)
    if not n:
        return {'n': 0}
    return {'n': n, 'mean_edge': sum(e[4] for e in ev) / n, 'hit': sum(e[4] > 0 for e in ev) / n,
            'mean_raw': sum(e[3] for e in ev) / n}


def bootstrap(ev, seed=7, boot=BOOT):
    """Month-block bootstrap of the mean edge. Returns (lo, hi, p) with p = P(mean <= 0)."""
    months = defaultdict(lambda: [0.0, 0])
    for e in ev:
        months[e[2]][0] += e[4]
        months[e[2]][1] += 1
    blocks = list(months.values())
    m = len(blocks)
    if len(ev) < 20 or m < 8:
        return None, None, None
    rng = random.Random(seed)
    means = []
    for _ in range(boot):
        s = cnt = 0
        for _ in range(m):
            a = blocks[rng.randrange(m)]
            s += a[0]
            cnt += a[1]
        means.append(s / cnt)
    means.sort()
    return means[int(0.025 * boot)], means[int(0.975 * boot) - 1], (sum(v <= 0 for v in means) + 1) / (boot + 1)


def t_stat(ev):
    months = defaultdict(lambda: [0.0, 0])
    for e in ev:
        months[e[2]][0] += e[4]
        months[e[2]][1] += 1
    vals = [a[0] / a[1] for a in months.values()]
    if len(vals) < 4:
        return None
    mean = sum(vals) / len(vals)
    sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / (len(vals) - 1))
    return mean / (sd / math.sqrt(len(vals))) if sd else None


def benjamini_hochberg(pvals):
    order = sorted(range(len(pvals)), key=lambda k: pvals[k])
    m, adj, prev = len(pvals), [None] * len(pvals), 1.0
    for rank in range(m, 0, -1):
        k = order[rank - 1]
        prev = min(prev, pvals[k] * m / rank)
        adj[k] = prev
    return adj


def verdict(pooled, p_adj, holdout_time, holdout_tk, t=None, dsr=None):
    """Judged on factor-adjusted alpha. 'Validated' needs every one of: BH q < 0.10, month-clustered t >= 3,
    deflated Sharpe >= 0.95, and a positive edge in both holdouts. 'Wrong way' is a reliable reversal (clustered t <= -2)."""
    if pooled.get('n', 0) < 60:
        return 'Too few events'
    edge = pooled['mean_edge']
    if t is None:
        t = pooled.get('t')
    if edge < 0 and t is not None and t <= -2.0:
        return 'Wrong way'
    if (edge > 0 and p_adj is not None and p_adj < 0.10 and (t or 0) >= T_HURDLE and (dsr or 0) >= DSR_BAR and
            holdout_time.get('n', 0) >= 20 and holdout_time.get('mean_edge', 0) > 0 and
            holdout_tk.get('n', 0) >= 20 and holdout_tk.get('mean_edge', 0) > 0):
        return 'Validated'
    if edge > 0 and (holdout_time.get('mean_edge') or 0) > 0:
        return 'Promising, unconfirmed'
    return 'No edge'


# ------------------------------------------------------------------ trades

def generic_rows(p, sid, cfg):
    x, trig = p['x'], p['trig'][sid]
    d = S.DEFS[sid]
    cost = cfg.cost_bps / 10000
    rows, plans = [], {}
    for i in range(x.n):
        a, c = x.atr[i], x.c[i]
        row = {'date': x.dates[i], 'close': c, 'atr14': a, 'setup': None, 'plan': None,
               'exit': bool(trig['sell'][i]), 'reasons': []}
        if a and i >= S.WARMUP and i < x.n - 1:
            stop, target = c - 2 * a, c + 4 * a
            rr = (target * (1 - cost) - c * (1 + cost)) / (c * (1 + cost) - stop * (1 - cost)) if stop > 0 else -1
            if stop > 0 and rr >= cfg.min_rr:
                plans[i] = {'reference': c, 'stop': stop, 'target': target, 'rr': rr,
                            'min_open': c - cfg.max_gap_atr * a, 'max_open': c + cfg.max_gap_atr * a}
        rows.append(row)
    return rows, plans, d


def run_trades(p, rows, plans, setup_idx, d, cfg):
    for i, r in enumerate(rows):
        r['setup'], r['plan'] = (d.name, plans[i]) if i in setup_idx and i in plans else (None, None)
    return replay(p['x'].bars, rows, cfg, start_index=S.WARMUP)


def trade_stats(trades, tickers_years):
    n = len(trades)
    if not n:
        return {'trades': 0}
    r = [t['r_multiple'] for t in trades]
    wins, losses = [v for v in r if v > 0], [v for v in r if v <= 0]
    months = defaultdict(lambda: [0.0, 0])
    for t in trades:
        months[t['entry_date'][:7]][0] += t['r_multiple']
        months[t['entry_date'][:7]][1] += 1
    return {'trades': n, 'mean_r': sum(r) / n, 'median_r': sorted(r)[n // 2], 'win_rate': len(wins) / n,
            'profit_factor': sum(wins) / -sum(losses) if losses and sum(losses) < 0 else None,
            'avg_bars': sum(t['bars_held'] for t in trades) / n,
            'per_ticker_year': n / tickers_years,
            'exit_reasons': _count(t['reason'] for t in trades)}


def _count(items):
    out = defaultdict(int)
    for k in items:
        out[k] += 1
    return dict(out)


# ------------------------------------------------------------------ main study

def study(data, bench, group, draws, log):
    bench_pairs = [(b['date'], b['close']) for b in bench]
    factors = make_factors(data, bench)
    prepped = {}
    for sym, bars in data.items():
        prepped[sym] = prep(sym, bars, bench_pairs, factors)
    log(f'signals computed for {len(prepped)} symbols')
    ticker_years = sum((p['x'].n - S.WARMUP) / 252 for p in prepped.values())
    ty_hold = sum(sum(1 for d in p['x'].dates[S.WARMUP:] if d >= SPLIT) / 252 for p in prepped.values())
    result, flat = {}, []
    for d, _ in S.SIGNALS:
        entry = {'name': d.name, 'family': d.family, 'buy_rule': d.buy, 'sell_rule': d.sell,
                 'ttl': d.ttl, 'hold': d.hold}
        for side in ('buy', 'sell'):
            total = sum(sum(p['trig'][d.id][side][S.WARMUP:]) for p in prepped.values())
            block = {'triggers_per_ticker_year': total / ticker_years}
            for h in HORIZONS:
                ev = {s: events_for(p, d.id, side, h) for s, p in prepped.items()}
                allev = [e for v in ev.values() for e in v]
                cuts = {
                    'all': allev,
                    'design_time': [e for e in allev if e[1] < SPLIT],
                    'holdout_time': [e for e in allev if e[1] >= SPLIT],
                    'design_tickers': [e for s, v in ev.items() if group[s] == 'design' for e in v],
                    'holdout_tickers': [e for s, v in ev.items() if group[s] == 'holdout' for e in v],
                    'focus': [e for s in FOCUS for e in ev[s]],
                }
                hb = {k: summarize(v) for k, v in cuts.items()}
                lo, hi, p = bootstrap(allev)
                hb['all'].update({'ci95': [lo, hi] if lo is not None else None, 'p': p,
                                  'p_wrong': None if p is None else bootstrap_p_wrong(allev),
                                  't': t_stat(allev)})
                if h == PRIMARY:
                    hb['by_year'] = {}
                    for y in sorted({e[1][:4] for e in allev}):
                        yv = [e for e in allev if e[1][:4] == y]
                        hb['by_year'][y] = {'n': len(yv), 'mean_edge': sum(e[4] for e in yv) / len(yv)}
                    hb['by_ticker'] = {s: summarize(v) for s, v in ev.items() if len(v) >= 5}
                block[f'h{h}'] = hb
            block['alpha'] = alpha_block(prepped, d.id, side, group)
            entry[side] = block
            flat.append((d.id, side))
        result[d.id] = entry
    adj = benjamini_hochberg([result[i][sd]['alpha']['all'].get('p') or 1.0 for i, sd in flat])
    srs = [ST.sharpe(result[i][sd]['alpha']['monthly']) for i, sd in flat if len(result[i][sd]['alpha']['monthly']) >= 12]
    srs = [v for v in srs if v is not None]
    var_sr = sum((v - sum(srs) / len(srs)) ** 2 for v in srs) / (len(srs) - 1)
    n_trials = ST.ledger_total()
    for (sid, side), q in zip(flat, adj):
        a = result[sid][side]['alpha']
        a['all']['p_bh'] = q
        a['all']['dsr'] = ST.deflated_sharpe(a['monthly'], n_trials, var_sr) if len(a['monthly']) >= 12 else None
        a['n_trials'], a['var_sr'] = n_trials, var_sr
        a['verdict_inputs'] = {'t': a['all'].get('t'), 'dsr': a['all']['dsr'], 'q': q}
        result[sid][side]['verdict'] = verdict(a['all'], q, a['holdout_time'], a['holdout_tickers'],
                                               a['all'].get('t'), a['all']['dsr'])
        result[sid][side]['raw_verdict'] = verdict(result[sid][side][f'h{PRIMARY}']['all'], None,
                                                   result[sid][side][f'h{PRIMARY}']['holdout_time'],
                                                   result[sid][side][f'h{PRIMARY}']['holdout_tickers'])
    log('event study done')

    cfg_base = dict(cost_bps=COST * 10000, min_rr=1.5, cooldown=3, max_gap_atr=0.5)
    rng = random.Random(11)
    for d, _ in S.SIGNALS:
        actual, null_means = signal_trades(prepped, d, cfg_base, draws, rng)
        st = trade_stats(actual, ticker_years)
        ev = [(0, t['entry_date'], t['entry_date'][:7], 0, t['r_multiple'], 0) for t in actual]
        lo, hi, _ = bootstrap(ev, seed=5)
        st['mean_r_ci95'] = [lo, hi] if lo is not None else None
        st['holdout_time'] = trade_stats([t for t in actual if t['entry_date'] >= SPLIT], ty_hold)
        st['design_time'] = trade_stats([t for t in actual if t['entry_date'] < SPLIT], ticker_years - ty_hold)
        if null_means and st['trades']:
            nulls = sorted(null_means)
            st['random_entry_null'] = {'draws': draws, 'mean_r_median': nulls[len(nulls) // 2],
                                       'mean_r_p95': nulls[int(0.95 * draws) - 1],
                                       'p': (sum(v >= st['mean_r'] for v in nulls) + 1) / (draws + 1)}
        result[d.id]['trades'] = st
        log(f"trades {d.id}: {st['trades']}")
    return prepped, result


def alpha_block(prepped, sid, side, group):
    ev = {s: events_for(p, sid, side, PRIMARY, alpha=True) for s, p in prepped.items() if p['afwd'] is not None}
    allev = [e for v in ev.values() for e in v]
    hold_t = [e for e in allev if e[1] >= SPLIT]
    hold_k = [e for s, v in ev.items() if group[s] == 'holdout' for e in v]
    block = {'all': summarize(allev), 'holdout_time': summarize(hold_t), 'holdout_tickers': summarize(hold_k),
             'monthly': monthly_means(allev)}
    if allev:
        lo, hi, p = bootstrap(allev)
        block['all'].update({'ci95': [lo, hi] if lo is not None else None, 'p': p, 't': t_stat(allev),
                             'p_wrong': None if p is None else bootstrap_p_wrong(allev)})
    return block


def write_ledger(path=ST.LEDGER):
    """Every statistical look at a predictive claim, counted. Deflated Sharpe uses the running total."""
    n_sig = len(S.SIGNALS)
    rounds = [
        {'name': 'round-1 exploratory event study', 'looks': n_sig * 2 * len(HORIZONS) + 1,
         'detail': f'{n_sig} signals x buy/sell x {len(HORIZONS)} horizons, plus the agreement score'},
        {'name': 'round-2 pre-registered confirmation (unseen tickers)', 'looks': 17,
         'detail': 'H1-H4, two supplementary pooled tests, 11 per-signal comparisons against random entries'},
        {'name': 'round-3 alpha-adjusted rerun and sensitivity dial', 'looks': n_sig * 2 + len(S.DIAL) * 2,
         'detail': f'{n_sig} signals x buy/sell on factor-adjusted returns; {len(S.DIAL)} dial settings x buy/sell'},
        {'name': 'round-5 gaps, mean stretches and two new signals', 'looks': 13,
         'detail': 'gap_fill and zscore x buy/sell x exploratory/unseen stocks (8); gap fill vs random-level control (all/up/down, 10 sessions) (3); mean stretch vs control (below/above) (2)'},
        {'name': 'round-4 fortune teller backtest', 'looks': 8,
         'detail': '3 reading buckets x raw/alpha, plus bullish-minus-bearish spread and ordering on both bases'},
    ]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps({'rounds': rounds, 'total_looks': sum(r['looks'] for r in rounds)}, indent=1))
    return sum(r['looks'] for r in rounds)


def dial_study(prepped, group, log):
    """Evaluate each sensitivity setting's calls: how often it calls and what followed (10 sessions)."""
    out = {}
    ticker_years = sum((p['x'].n - S.WARMUP) / 252 for p in prepped.values())
    for p in prepped.values():
        p['fa'] = S.fresh_arrays(p['trig'], p['x'].n)
    for setting in S.DIAL:
        block = {'rule': S.DIAL_RULES[setting]}
        series = {s: S.dial_series(p['fa'], setting, p['x'].n) for s, p in prepped.items()}
        for side in ('buy', 'sell'):
            onsets = {s: [i for i in range(1, len(v)) if v[i] == side and v[i - 1] != side] for s, v in series.items()}
            calls = sum(len(v) for v in onsets.values())
            res = {'calls_per_ticker_year': calls / ticker_years,
                   'days_in_state': sum(sum(1 for x in v[S.WARMUP:] if x == side) for v in series.values()) /
                                    sum(len(v) - S.WARMUP for v in series.values())}
            for kind, alpha in (('raw', False), ('alpha', True)):
                ev = {s: events_at(p, onsets[s], side, PRIMARY, alpha=alpha) for s, p in prepped.items()}
                allev = [e for v in ev.values() for e in v]
                entry = summarize(allev)
                if allev:
                    lo, hi, pv = bootstrap(allev, boot=1000)
                    entry.update({'ci95': [lo, hi] if lo is not None else None, 'p': pv, 't': t_stat(allev)})
                entry['holdout_time'] = summarize([e for e in allev if e[1] >= SPLIT])
                entry['focus'] = summarize([e for s in FOCUS for e in ev.get(s, [])])
                res[kind] = entry
            block[side] = res
        out[setting] = block
        log(f"dial {setting}: buy {block['buy']['calls_per_ticker_year']:.1f}/yr sell {block['sell']['calls_per_ticker_year']:.1f}/yr")
    return out


def oracle_study(prepped, group, log):
    """Backtest of the fortune teller's fixed rules (price-based voters only; event cautions never change its score).

    For each reading bucket: what followed over 10 sessions versus the stock's own earlier average, raw and net of
    market/size/growth exposure, with month-block intervals and the usual time / ticker holdouts."""
    scores = {}
    for sym, p in prepped.items():
        fa = p.get('fa') or S.fresh_arrays(p['trig'], p['x'].n)
        scores[sym] = ORC.series(p['x'], S.dial_series(fa, 'balanced', p['x'].n))
    tests = {'bullish': lambda v: v >= 2, 'neutral': lambda v: -1 <= v <= 1, 'bearish': lambda v: v <= -2}
    out, total = {}, 0
    for name, test in tests.items():
        entry = {}
        for kind, alpha in (('raw', False), ('alpha', True)):
            ev = {}
            for sym, p in prepped.items():
                fwd, base = (p['afwd'], p['abase']) if alpha else (p['fwd'], p['base'])
                if fwd is None:
                    continue
                ev[sym] = [(i, p['x'].dates[i], p['x'].dates[i][:7], fwd[PRIMARY][i], fwd[PRIMARY][i] - base[PRIMARY][i], p['x'].dates[i])
                           for i in range(S.WARMUP, p['x'].n)
                           if scores[sym][i] is not None and test(scores[sym][i])
                           and fwd[PRIMARY][i] is not None and base[PRIMARY][i] is not None]
            allev = [e for v in ev.values() for e in v]
            st = summarize(allev)
            if allev:
                lo, hi, pv = bootstrap(allev, boot=1000)
                st.update({'ci95': [lo, hi] if lo is not None else None, 'p': pv, 't': t_stat(allev)})
            st['design_time'] = summarize([e for e in allev if e[1] < SPLIT])
            st['holdout_time'] = summarize([e for e in allev if e[1] >= SPLIT])
            st['holdout_tickers'] = summarize([e for s_, v in ev.items() if group[s_] == 'holdout' for e in v])
            st['focus'] = summarize([e for s_ in FOCUS for e in ev.get(s_, [])])
            entry[kind] = st
        out[name] = entry
        total += sum(1 for sym in scores for v in scores[sym][S.WARMUP:] if v is not None and test(v))
    for name in out:
        out[name]['share_of_days'] = sum(1 for sym in scores for v in scores[sym][S.WARMUP:] if v is not None and tests[name](v)) / max(1, total)
    for kind in ('raw', 'alpha'):
        a, b, c = (out[k][kind].get('mean_edge') for k in ('bullish', 'neutral', 'bearish'))
        out[f'{kind}_spread'] = None if None in (a, c) else a - c
        out[f'{kind}_ordered'] = None not in (a, b, c) and a > b > c
    out['rule_version'] = ORC.RULE_VERSION
    log(f"oracle: bullish {out['bullish']['raw'].get('mean_edge', 0) * 100:+.2f}% / bearish {out['bearish']['raw'].get('mean_edge', 0) * 100:+.2f}% (raw 10-session edge)")
    return out


def signal_trades(prepped, d, cfg_base, draws, rng):
    """Actual trades for signal ``d`` across ``prepped`` plus ``draws`` random-entry pooled mean-R values."""
    cfg = Config(max_hold=d.hold, **cfg_base)
    actual, built, n_setups = [], {}, {}
    for sym, p in prepped.items():
        rows, plans, _ = generic_rows(p, d.id, cfg)
        built[sym] = (rows, plans)
        idx = {i for i, t in enumerate(p['trig'][d.id]['buy']) if t}
        n_setups[sym] = len([i for i in idx if i in plans])
        actual.extend(run_trades(p, rows, plans, idx, d, cfg)['trades'])
    null_means = []
    for _ in range(draws if actual else 0):
        pool = []
        for sym, p in prepped.items():
            rows, plans = built[sym]
            eligible = sorted(plans)
            if eligible and n_setups[sym]:
                pick = set(rng.sample(eligible, min(len(eligible), n_setups[sym])))
                pool.extend(run_trades(p, rows, plans, pick, d, cfg)['trades'])
        null_means.append(sum(t['r_multiple'] for t in pool) / len(pool) if pool else 0.0)
    return actual, null_means


def bootstrap_p_wrong(ev):
    """P(mean edge >= 0) under the same month bootstrap: small means the signal is reliably backwards."""
    months = defaultdict(lambda: [0.0, 0])
    for e in ev:
        months[e[2]][0] += e[4]
        months[e[2]][1] += 1
    blocks = list(months.values())
    rng = random.Random(9)
    m, hits = len(blocks), 0
    for _ in range(1000):
        s = c = 0
        for _ in range(m):
            a = blocks[rng.randrange(m)]
            s += a[0]
            c += a[1]
        hits += s / c >= 0
    return (hits + 1) / 1001


# ------------------------------------------------------------------ conviction

def band_events(prepped, st_by_sym, lo_date=None, hi_date=None, h=PRIMARY):
    by_band = defaultdict(list)
    for sym, p in prepped.items():
        x, st = p['x'], st_by_sym[sym]
        for i in range(S.WARMUP, x.n):
            d = x.dates[i]
            if (lo_date and d < lo_date) or (hi_date and d >= hi_date):
                continue
            f, b = p['fwd'][h][i], p['base'][h][i]
            if f is None or b is None:
                continue
            score, _ = S.conviction_at(st, i)
            by_band[S.conviction_label(score)].append((i, d, d[:7], f, f - b, d))
    return by_band


def conviction_study(prepped, group, result, log):
    full = {s: S.stances(p['trig']) for s, p in prepped.items()}
    labels = ('Strong buy', 'Buy', 'Neutral', 'Sell', 'Strong sell')
    out = {'labels': labels, 'note': 'Forward 10-session edge vs the ticker baseline; signed so that positive = higher than baseline.'}
    by = band_events(prepped, full)
    out['all'] = {}
    for lab in labels:
        ev = by.get(lab, [])
        lo, hi, p = bootstrap(ev, boot=1000) if ev else (None, None, None)
        s = summarize(ev)
        s.update({'ci95': [lo, hi] if lo is not None else None,
                  'share_of_days': len(ev) / max(1, sum(len(v) for v in by.values()))})
        out['all'][lab] = s
    for name, lo_d, hi_d in (('design_time', None, SPLIT), ('holdout_time', SPLIT, None)):
        b = band_events(prepped, full, lo_d, hi_d)
        out[name] = {lab: summarize(b.get(lab, [])) for lab in labels}
    hold = {s: full[s] for s in prepped if group[s] == 'holdout'}
    hp = {s: prepped[s] for s in hold}
    b = band_events(hp, hold)
    out['holdout_tickers'] = {lab: summarize(b.get(lab, [])) for lab in labels}
    edges = [out['all'][l].get('mean_edge') for l in labels]
    out['monotonic'] = all(a is not None and b_ is not None and a > b_ for a, b_ in zip(edges, edges[1:]))
    out['spread_strong_buy_minus_strong_sell'] = (edges[0] - edges[-1]) if None not in (edges[0], edges[-1]) else None

    # Walk-forward: a side may vote in year Y only if evidence completed before Y supports it.
    years = sorted({d[:4] for p in prepped.values() for d in p['x'].dates if d[:4] >= '2020'})
    wf_events, raw_events, gates = defaultdict(list), defaultdict(list), {}
    for y in years:
        cutoff = f'{y}-01-01'
        enabled = set()
        for sid in S.DEFS:
            for side in ('buy', 'sell'):
                ev = [e for p in prepped.values() for e in events_for(p, sid, side, PRIMARY) if e[5] < cutoff]
                t = t_stat(ev)
                if len(ev) >= 40 and t is not None and t >= 1.0 and sum(e[4] for e in ev) > 0:
                    enabled.add((sid, side))
        gates[y] = sorted(f'{a}:{b}' for a, b in enabled)
        st_y = {s: S.stances(p['trig'], enabled) for s, p in prepped.items()}
        for sym, p in prepped.items():
            x = p['x']
            for i in range(S.WARMUP, x.n):
                if x.dates[i][:4] != y:
                    continue
                f, b = p['fwd'][PRIMARY][i], p['base'][PRIMARY][i]
                if f is None or b is None:
                    continue
                score, _ = S.conviction_at(st_y[sym], i)
                wf_events[S.conviction_label(score)].append((i, x.dates[i], x.dates[i][:7], f, f - b, x.dates[i]))
                score0, _ = S.conviction_at(full[sym], i)
                raw_events[S.conviction_label(score0)].append((i, x.dates[i], x.dates[i][:7], f, f - b, x.dates[i]))
    out['walk_forward'] = {'years': years, 'enabled_by_year': gates,
                           'gated': {l: summarize(wf_events.get(l, [])) for l in labels},
                           'ungated_same_period': {l: summarize(raw_events.get(l, [])) for l in labels}}
    for l in labels:
        ev = wf_events.get(l, [])
        if ev:
            lo, hi, p = bootstrap(ev, boot=1000)
            out['walk_forward']['gated'][l].update({'ci95': [lo, hi] if lo is not None else None})
    log('conviction study done')
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--data-dir', default='validation/data')
    ap.add_argument('--output', default='validation/signal_evidence.json')
    ap.add_argument('--null-draws', type=int, default=40)
    args = ap.parse_args()
    t0 = time.time()
    log = lambda m: print(f'[{time.time() - t0:5.0f}s] {m}', flush=True)
    data, bench, group = load(args.data_dir)
    log(f'trial ledger: {write_ledger()} statistical looks to date')
    log(f'{len(data)} symbols, design={sum(v == "design" for v in group.values())}, holdout={sum(v == "holdout" for v in group.values())}')
    prepped, result = study(data, bench, group, args.null_draws, log)
    conv = conviction_study(prepped, group, result, log)
    dial = dial_study(prepped, group, log)
    oracle_result = oracle_study(prepped, group, log)
    digest = hashlib.sha256(json.dumps({s: [b['close'] for b in bars] for s, bars in sorted(data.items())},
                                       separators=(',', ':')).encode()).hexdigest()
    out = {'rule_version': S.RULE_VERSION, 'primary_horizon': PRIMARY, 'split_date': SPLIT,
           'universe': {s: {'group': group[s], 'bars': len(b), 'from': b[0]['date'], 'to': b[-1]['date']}
                        for s, b in sorted(data.items())},
           'input_sha256': digest, 'cost_per_side': COST, 'bootstrap': {'resamples': BOOT, 'block': 'calendar month'},
           'signals': result, 'conviction': conv, 'dial': dial, 'oracle': oracle_result,
           'hurdles': {'t': T_HURDLE, 'dsr': DSR_BAR, 'fdr_q': 0.10, 'trial_looks': ST.ledger_total()},
           'factors': 'market = SPY, size = IWM-SPY, growth = QQQ-SPY; rolling 252-day betas known before the signal bar'}
    dest = Path(args.output)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=1, allow_nan=False))
    log(f'wrote {dest}')


if __name__ == '__main__':
    main()
