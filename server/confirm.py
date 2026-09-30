"""Run the pre-registered confirmation test (validation/PREREGISTERED.md) once, on unseen tickers.

python -m server.confirm
Nothing here was tuned: the hypotheses, signal lists and thresholds were fixed before the data was fetched.
"""
import argparse
import json
import random
import time
from collections import defaultdict
from pathlib import Path

from . import signals as S
from .indicators import sanitize_bars, validate_bars
from .research import (COST, HORIZONS, PRIMARY, band_events, events_for, prep, signal_trades, summarize)

TREND = ('donchian', 'supertrend', 'ma_cross', 'rs_leader', 'high52', 'keel_swing', 'gap')
REVERT = ('rsi2', 'bollinger_rev', 'ibs', 'dip_rebound')


def joint_bootstrap(groups, boot=3000, seed=3):
    """groups {name: [(month, value)]}; statistic = average over groups of the group mean,
    resampling calendar months jointly so cross-signal dependence is preserved."""
    months = sorted({m for v in groups.values() for m, _ in v})
    cells = {g: defaultdict(lambda: [0.0, 0]) for g in groups}
    for g, v in groups.items():
        for m, x in v:
            cells[g][m][0] += x
            cells[g][m][1] += 1

    def stat(chosen):
        vals = []
        for g in groups:
            s = c = 0
            for m in chosen:
                a = cells[g].get(m)
                if a:
                    s += a[0]
                    c += a[1]
            if c:
                vals.append(s / c)
        return sum(vals) / len(vals) if vals else 0.0

    point = stat(months)
    rng = random.Random(seed)
    draws = sorted(stat([months[rng.randrange(len(months))] for _ in months]) for _ in range(boot))
    return {'estimate': point, 'ci95': [draws[int(0.025 * boot)], draws[int(0.975 * boot) - 1]],
            'p_one_sided': (sum(v <= 0 for v in draws) + 1) / (boot + 1),
            'groups': {g: len(v) for g, v in groups.items()}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data-dir', default='validation/data')
    ap.add_argument('--output', default='validation/confirmation.json')
    ap.add_argument('--null-draws', type=int, default=100)
    args = ap.parse_args()
    t0 = time.time()
    root = Path(args.data_dir)
    bench = json.loads((root / 'QQQ.json').read_text())
    pairs = [(b['date'], b['close']) for b in bench]
    data = {}
    for p in sorted((root / 'confirm').glob('*.json')):
        if not p.stem.startswith('_'):
            bars, _ = sanitize_bars(json.loads(p.read_text()))
            validate_bars(bars)
            data[p.stem] = bars
    exploratory = {p.stem for p in (root / 'universe').glob('*.json')} | {'MSTR', 'TSLA', 'QQQ'}
    assert not exploratory & set(data), 'confirmation universe must not overlap the exploratory one'
    prepped = {s: prep(s, b, pairs) for s, b in data.items()}
    print(f'{len(prepped)} unseen tickers prepared in {time.time() - t0:.0f}s', flush=True)
    cfg = dict(cost_bps=COST * 10000, min_rr=1.5, cooldown=3, max_gap_atr=0.5)
    rng = random.Random(21)
    out = {'hypotheses': {}, 'tickers': sorted(data), 'null_draws': args.null_draws, 'per_signal': {}}

    excess = {}
    for d, _ in S.SIGNALS:
        if d.id not in TREND + REVERT:
            continue
        actual, nulls = signal_trades(prepped, d, cfg, args.null_draws, rng)
        nulls.sort()
        med = nulls[len(nulls) // 2]
        mean = sum(t['r_multiple'] for t in actual) / len(actual)
        excess[d.id] = [(t['entry_date'][:7], t['r_multiple'] - med) for t in actual]
        out['per_signal'][d.id] = {'trades': len(actual), 'mean_r': mean, 'null_median': med,
                                   'null_p95': nulls[int(0.95 * len(nulls)) - 1],
                                   'p_vs_null': (sum(v >= mean for v in nulls) + 1) / (len(nulls) + 1)}
        print(f"  {d.id:14s} trades={len(actual):5d} meanR={mean:+.3f} nullMed={med:+.3f}", flush=True)
    out['hypotheses']['H1_trend_family'] = {**joint_bootstrap({k: excess[k] for k in TREND}), 'unit': 'R per trade over random-entry null'}
    out['hypotheses']['H2_mean_reversion'] = {**joint_bootstrap({k: excess[k] for k in REVERT}), 'unit': 'R per trade over random-entry null'}

    sells = {}
    for d, _ in S.SIGNALS:
        sells[d.id] = [(e[2], e[4]) for p in prepped.values() for e in events_for(p, d.id, 'sell', PRIMARY)]
    out['hypotheses']['H3_sell_triggers'] = {**joint_bootstrap(sells), 'unit': 'edge: below-baseline 10-session return, signed positive'}
    buys = {d.id: [(e[2], e[4]) for p in prepped.values() for e in events_for(p, d.id, 'buy', PRIMARY)] for d, _ in S.SIGNALS}
    out['hypotheses']['H3b_buy_triggers_all'] = {**joint_bootstrap(buys), 'unit': 'edge over baseline, 10 sessions'}
    out['hypotheses']['H3c_trend_buy_triggers'] = {**joint_bootstrap({k: buys[k] for k in TREND}), 'unit': 'edge over baseline, 10 sessions'}

    st = {s: S.stances(p['trig']) for s, p in prepped.items()}
    bands = band_events(prepped, st)
    labels = ('Strong buy', 'Buy', 'Neutral', 'Sell', 'Strong sell')
    edges = [summarize(bands.get(l, [])) for l in labels]
    vals = [e.get('mean_edge') for e in edges]
    out['hypotheses']['H4_agreement_score'] = {
        'bands': dict(zip(labels, edges)),
        'monotone': all(a is not None and b is not None and a > b for a, b in zip(vals, vals[1:])),
        'spread_strong_buy_minus_strong_sell': vals[0] - vals[-1] if None not in (vals[0], vals[-1]) else None}
    Path(args.output).write_text(json.dumps(out, indent=1, allow_nan=False))
    for k, v in out['hypotheses'].items():
        if 'estimate' in v:
            print(f"{k:26s} est={v['estimate']*100 if 'edge' in v['unit'] else v['estimate']:+.4f}{'%' if 'edge' in v['unit'] else 'R'}  CI95=[{v['ci95'][0]:+.4f},{v['ci95'][1]:+.4f}] p={v['p_one_sided']:.4f}")
        else:
            print(k, 'monotone=', v['monotone'], 'spread=', v['spread_strong_buy_minus_strong_sell'])
    print(f'done in {time.time() - t0:.0f}s')


if __name__ == '__main__':
    main()
